"""Main entry point for the TG_arr Telegram bot."""

import asyncio
import faulthandler
import hmac
import html
import signal
import logging
import os
import re
import sys
import threading
import time
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Any, Optional

import structlog
from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.exceptions import (
    TelegramBadRequest,
    TelegramForbiddenError,
    TelegramNetworkError,
    TelegramRetryAfter,
    TelegramServerError,
)
from aiogram.types import ErrorEvent

from bot.clients.base import background_calls
from bot.clients.registry import close_all as close_all_clients
from bot.clients.registry import get_qbittorrent
from bot.config import get_settings
from bot.db import Database
from bot.handlers import setup_routers
from bot.logging_utils import (
    TransientPollingFilter,
    describe_error,
    log_background_task_end,
    process_rss_mb,
)
from bot.middleware.auth import (
    AuthMiddleware,
    LoggingMiddleware,
    RateLimitMiddleware,
    StaleMessageMiddleware,
)
from bot.models import UserPreferences
from bot.services.live_status import EditOutcome, LiveStatusService, button_base
from bot.services.notification_service import NotificationService
from bot.ui.commands import bot_commands

# SEC-03: mask Telegram bot tokens in any log event value
_TOKEN_PATTERN = re.compile(r'bot\d+:[A-Za-z0-9_-]{30,}')
# Токен без префикса `bot` — так он выглядит в тексте исключения Telegram API
# и в конфиге. Применяется после `_TOKEN_PATTERN`, поэтому «bot***:***» не трогает.
_BARE_TOKEN_PATTERN = re.compile(r'\b\d{6,}:[A-Za-z0-9_-]{30,}')
# SEC-05: mask basic-auth-style credentials embedded in URLs (e.g. a proxy
# URL like http://user:pass@host leaking into an httpx exception message).
# Имя пользователя без `:` и пароль, ограниченный `/`: каждый кусок упирается
# в разделитель, поэтому разбор линеен (прежнее `[^/\s@]+:[^/\s@]+@` на строке
# «://a:a:a:…» было квадратичным — 18 с на 100 КБ).
_USERINFO_PATTERN = re.compile(r'://[^/\s@:]+:[^/\s@]+@')
# Секреты в query текста исключения: httpx кладёт полный URL запроса в сообщение
# (Radarr/Sonarr/Prowlarr ходят с `?apikey=…`, Prowlarr-прокси — с `link=…`).
_QUERY_SECRET_PATTERN = re.compile(
    r'(?i)\b(apikey|api_key|link|token|passkey|torrent_pass)=[^&\s"\']+'
)


def _mask_value(v: str) -> str:
    v = _TOKEN_PATTERN.sub('bot***:***', v)
    v = _BARE_TOKEN_PATTERN.sub('***:***', v)
    v = _USERINFO_PATTERN.sub('://***:***@', v)
    v = _QUERY_SECRET_PATTERN.sub(r'\1=***', v)
    return v


def _mask_recursive(value):
    """SEC-05: recurse into dict/list/tuple values so secrets nested inside
    structured kv values (not just top-level strings) get masked too."""
    if isinstance(value, str):
        return _mask_value(value)
    if isinstance(value, dict):
        return {k: _mask_recursive(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_mask_recursive(v) for v in value]
    if isinstance(value, tuple):
        return tuple(_mask_recursive(v) for v in value)
    return value


def _mask_tokens(logger, method_name, event_dict):
    """Structlog processor that redacts secrets from log values (recursive)."""
    for k, v in list(event_dict.items()):
        event_dict[k] = _mask_recursive(v)
    return event_dict


def _liveness_watchdog(
    alive_path: str = "/tmp/tgarr-alive",
    max_silence_seconds: int = 120,
    poll_interval_seconds: int = 15,
) -> None:
    # DEPLOY-05: OS-thread watchdog — kills the process when the asyncio loop
    # stalls. Must run outside the event loop: a hung loop would silence any
    # asyncio task (including _liveness_touch), so only an independent thread
    # can escape. On stall we dump all thread stacks to stderr (captured by
    # `docker logs`) before os._exit(1); `restart: unless-stopped` revives us.
    time.sleep(max_silence_seconds)
    p = Path(alive_path)
    while True:
        try:
            age = time.time() - p.stat().st_mtime
        except FileNotFoundError:
            age = max_silence_seconds + 1
        if age > max_silence_seconds:
            sys.stderr.write(
                f"[watchdog] liveness file stale for {age:.0f}s — "
                f"dumping threads and exiting\n"
            )
            sys.stderr.flush()
            faulthandler.dump_traceback(file=sys.stderr, all_threads=True)
            os._exit(1)
        time.sleep(poll_interval_seconds)


# OBS-01: these stdlib loggers are extremely chatty at INFO (one bare line per
# HTTP call / per Telegram update / per webhook access) and bypass structlog's
# JSON+mask pipeline entirely when left on logging.basicConfig's default
# formatter. Silencing them to WARNING keeps signal-to-noise sane; routing
# them through ProcessorFormatter below keeps anything that DOES get through
# (e.g. an aiogram network error containing a URL) JSON-formatted and masked.
_NOISY_STDLIB_LOGGERS = ("httpx", "httpcore", "aiogram.event", "aiohttp.access")


def setup_logging(log_level: str, log_format: str = "json") -> None:
    """Configure structured logging.

    OBS-13: ``log_format`` (json|console) is independent of ``log_level`` —
    switching to DEBUG for diagnostics must not silently swap the prod log
    stream to a non-JSON ConsoleRenderer.
    """
    level = getattr(logging, log_level.upper(), logging.INFO)
    renderer = (
        structlog.dev.ConsoleRenderer()
        if log_format == "console"
        else structlog.processors.JSONRenderer()
    )

    shared_processors: list[structlog.typing.Processor] = [
        structlog.contextvars.merge_contextvars,
        structlog.processors.add_log_level,
        # OBS-01: без этого `exc_info=True` уходил в JSON как `"exc_info": true`
        # (трейсбека нет), а `exc_info=e` — как repr, мимо маскировки. Здесь
        # исключение становится строкой `exception`, которую `_mask_tokens`
        # ниже уже чистит. Тот же список служит foreign_pre_chain для stdlib.
        structlog.processors.format_exc_info,
        _mask_tokens,
        structlog.processors.TimeStamper(fmt="iso"),
    ]

    # OBS-01: stdlib logging (aiogram/httpx/aiohttp/etc.) is routed through a
    # structlog ProcessorFormatter so it lands on the same JSON+mask pipeline
    # as structlog-native events instead of bare unstructured lines.
    formatter = structlog.stdlib.ProcessorFormatter(
        foreign_pre_chain=shared_processors,
        processors=[
            structlog.stdlib.ProcessorFormatter.remove_processors_meta,
            renderer,
        ],
    )
    handler = logging.StreamHandler(stream=sys.stdout)
    handler.setFormatter(formatter)

    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(level)

    for name in _NOISY_STDLIB_LOGGERS:
        logging.getLogger(name).setLevel(logging.WARNING)

    # Log review 2026-10-10: Telegram's nightly 502/429 burst on getUpdates is
    # retried by aiogram itself — WARNING, unless it lasts (see the filter).
    dispatcher_logger = logging.getLogger("aiogram.dispatcher")
    if not any(isinstance(f, TransientPollingFilter) for f in dispatcher_logger.filters):
        dispatcher_logger.addFilter(TransientPollingFilter())

    # Configure structlog
    structlog.configure(
        processors=[
            *shared_processors,
            structlog.stdlib.ProcessorFormatter.wrap_for_formatter,
        ],
        wrapper_class=structlog.make_filtering_bound_logger(level),
        context_class=dict,
        logger_factory=structlog.stdlib.LoggerFactory(),
        cache_logger_on_first_use=True,
    )


async def on_startup(
    bot: Bot,
    db: Database,
    notification_service: Optional[NotificationService],
) -> None:
    """Startup handler."""
    logger = structlog.get_logger()

    # Clean up old sessions
    cleaned_sessions = await db.cleanup_old_sessions(hours=24)
    if cleaned_sessions > 0:
        logger.info("Cleaned up old sessions", count=cleaned_sessions)

    # Clean up old searches
    cleaned_searches = await db.cleanup_old_searches(days=7)
    if cleaned_searches > 0:
        logger.info("Cleaned up old searches", count=cleaned_searches)

    # Start notification service if configured
    if notification_service:
        # Subscribe all allowed users to notifications: env allowlist (#6:
        # DB-04/BUG-15/LOGIC-08) UNION runtime-granted DB allowlist, so users
        # added via /adduser also receive download-completion notifications.
        settings = get_settings()
        db_user_ids = await db.list_allowed_users()
        for user_id in set(settings.allowed_tg_ids) | set(settings.admin_tg_ids) | set(db_user_ids):
            notification_service.subscribe_user(user_id)

        # OBS-07: notification_service.start() already logs "Notification
        # service started" — don't duplicate it here.
        await notification_service.start()

    # PERF-08: warm up the clients so the first user search doesn't pay
    # DNS+TCP+TLS handshake (extra 0.5–1.5s on rpie4 over Wi-Fi).
    warmup = await _warm_up_clients(logger)

    # Get bot info
    bot_info = await bot.get_me()
    logger.info(
        "Bot started",
        username=bot_info.username,
        id=bot_info.id,
    )

    if not get_settings().webhook_listen_port:
        await publish_bot_commands(bot)

    # Tell the admins the bot is up and which backends answered — the warm-up
    # already probed them, so this costs nothing extra.
    settings = get_settings()
    db_user_ids = await db.list_allowed_users()
    await notify_admins_on_start(
        bot,
        admin_ids=sorted(set(settings.admin_tg_ids)),
        allowed_ids=sorted(set(settings.allowed_tg_ids) | set(db_user_ids)),
        warmup=warmup,
    )


async def publish_bot_commands(bot) -> None:
    """Publish the command menu to Telegram.

    Best-effort: the menu is cosmetic, and a Telegram hiccup here must not stop
    the bot from starting.
    """
    logger = structlog.get_logger()
    commands = bot_commands()
    try:
        await bot.set_my_commands(commands)
    except Exception as e:
        logger.warning("bot_commands_publish_failed", error=describe_error(e))
        return
    logger.info("bot_commands_published", count=len(commands))


#: Display names for the warm-up probe keys, in the order they're shown.
#: Обязательные сервисы идут первыми: по ним судят «жив ли стек вообще».
#: Аудит 2026-08-13 — после отката на *arr (11.08) `_warm_up_clients` снова
#: щупает Radarr/Sonarr/Prowlarr, но этот список остался от эпохи музыки, и
#: карточка писала «✅ Бот готов к работе!» при лежащем Radarr. Probe и
#: отображение обязаны меняться вместе.
_BACKEND_LABELS = (
    ("radarr", "🎬 Radarr"),
    ("sonarr", "📺 Sonarr"),
    ("prowlarr", "🔍 Prowlarr"),
    ("lidarr", "🎵 Lidarr"),
    ("slskd", "🎧 slskd"),
)


def _format_backend_line(label: str, outcome) -> str:
    """One "service: state" line for the startup card.

    `outcome` mirrors `_warm_up_clients`: None = not configured, ("error", msg)
    = the probe raised, (ok, elapsed_ms) otherwise. A probe error goes through
    the same masking as the logs (it can carry a URL with embedded
    credentials — the TMDb proxy URL does) and is escaped, because the message
    is sent with parse_mode=HTML.
    """
    if outcome is None:
        return f"{label}: ⚪ не настроен"
    state, detail, *rest = outcome
    if state == "error":
        return f"{label}: ❌ {html.escape(_mask_value(str(detail)))[:80]}"
    if state:
        version = rest[0] if rest else None
        suffix = f" v{html.escape(str(version))}" if version else ""
        return f"{label}: ✅{suffix} · {detail:.0f} мс"
    return f"{label}: ❌ не отвечает"


def build_startup_message(
    *, warmup: dict, admin_ids: list, allowed_ids: list, version: Optional[str] = None
) -> str:
    """Render the "bot is up" card sent to admins.

    `version` is accepted for callers that know it out-of-band; normally each
    backend reports its own in the warm-up outcome and is rendered inline.
    """
    lines = [
        "🚀 <b>TG_arr запущен!</b>",
        "",
        f"⏰ Время: {time.strftime('%H:%M:%S %d.%m.%Y')}",
        f"👑 Администраторов: {len(admin_ids)}",
        f"👥 Разрешённых пользователей: {len(allowed_ids)}",
    ]
    backend_lines = [
        _format_backend_line(label, warmup.get(key))
        for key, label in _BACKEND_LABELS
        if key in warmup
    ]
    if backend_lines:
        lines.append("")
        lines.extend(backend_lines)

    lines.append("")
    lines.append("✅ Бот готов к работе!")
    return "\n".join(lines)


async def notify_admins_on_start(bot, *, admin_ids: list, allowed_ids: list, warmup: dict) -> None:
    """Send the startup card to every admin.

    Best-effort per admin: one who blocked the bot must not stop the others
    from being told, and a delivery failure must never abort startup.
    """
    if not get_settings().notify_admins_on_start or not admin_ids:
        return

    text = build_startup_message(warmup=warmup, admin_ids=admin_ids, allowed_ids=allowed_ids)
    from bot.ui.keyboards import Keyboards

    logger = structlog.get_logger()

    async def _send(admin_id: int) -> bool:
        try:
            # 2026-09-24 menu declutter: the card also swaps an old
            # 11-button reply keyboard for the new one.
            await bot.send_message(admin_id, text, parse_mode="HTML", reply_markup=Keyboards.main_menu())
        except Exception as e:
            logger.warning("startup_notify_failed", user_id=admin_id, error=describe_error(e))
            return False
        return True

    settings = get_settings()
    if settings.notify_chat_id:
        kwargs = {"parse_mode": "HTML"}
        if settings.notify_thread_id > 0:
            kwargs["message_thread_id"] = settings.notify_thread_id
        try:
            await bot.send_message(settings.notify_chat_id, text, **kwargs)
            outcomes = [True]
        except Exception as e:
            logger.warning("startup_notify_failed", user_id=settings.notify_chat_id, error=describe_error(e))
            outcomes = [False]
    else:
        outcomes = await asyncio.gather(*(_send(admin_id) for admin_id in admin_ids))
    # Log the success too: without it, "card never arrived" and "card was never
    # attempted" look identical in the logs.
    logger.info("startup_notify_sent", delivered=sum(outcomes), admins=len(admin_ids))


async def _warm_up_clients(logger) -> dict:
    """Run health checks in parallel to prime singleton HTTP clients.

    Returns the per-backend outcome map, which the startup notification
    reuses so the probe isn't repeated.

    Rollback 2026-08-11 (found during deploy verification): the *arr services
    were missing here. Removing the previous backend's entry left warm-up
    covering only the optional music backends, so a wrong RADARR_URL or a
    revoked API key stayed invisible until a user's first search failed —
    exactly what a startup probe exists to prevent. Radarr, Sonarr and
    Prowlarr are required configuration, so they belong in the probe most of
    all.
    """
    from bot.clients.registry import (
        get_lidarr,
        get_prowlarr,
        get_radarr,
        get_slskd,
        get_sonarr,
    )

    structlog.contextvars.bind_contextvars(component="warmup")
    try:
        async def _check(name, factory):
            try:
                client = await factory()
                if client is None:
                    return name, None
                ok, version, ms = await asyncio.wait_for(client.check_connection(), timeout=15.0)
                return name, (ok, ms, version)
            except Exception as e:
                # У `TimeoutError` от `wait_for` текста нет: карточка админа читалась «Radarr: ❌ »
                # без причины.
                return name, ("error", describe_error(e))

        results = await asyncio.gather(
            _check("radarr", get_radarr),
            _check("sonarr", get_sonarr),
            _check("prowlarr", get_prowlarr),
            _check("lidarr", get_lidarr),
            _check("slskd", get_slskd),
            return_exceptions=True,
        )
        summary = {name: outcome for r in results if isinstance(r, tuple) for name, outcome in [r]}
        logger.info("warmup_completed", summary=summary)
        return summary
    finally:
        structlog.contextvars.unbind_contextvars("component")


#: NOTIF-09: first health check after start, and the quick re-check after a
#: single failed check (seconds).
_HEALTH_FIRST_CHECK_S = 60
_HEALTH_RECHECK_S = 120


async def notify_admins(bot: Bot, admin_ids: Iterable[int], text: str, logger) -> int:
    """Разослать алерт админам и вернуть, сколько его получили (OBS-02)."""
    delivered = 0
    for admin_id in admin_ids:
        try:
            await send_telegram(bot, admin_id, text, is_alert=True)
            delivered += 1
        except Exception as e:
            logger.warning("health_alert_send_failed", user_id=admin_id, error=describe_error(e))
    return delivered


async def _health_watch(bot: Bot, admin_ids: list, logger, db: Optional[Database] = None) -> None:
    """Poll the four *arr services' health and alert admins when the stack
    degrades.

    Added after the 2026-07-29 incident: the indexers had been failing for six
    hours before anyone noticed. Rollback 2026-08-10 (Tasks 14/15): the
    previous backend's single `systemHealth` query gave one call visibility
    into per-indexer 24h success/fail ratios and the wanted-queue size;
    neither has an *arr equivalent in this rollback's scope — the queue is
    still visible on demand via /wanted (`bot/handlers/status.py`), just no
    longer proactively alerted on. What every *arr client already exposes is
    `check_connection()` — "is the service even reachable" — so that is the
    one signal this watch relies on now, across all four services. 15 minutes
    is frequent enough to catch a real outage and far too slow to add
    meaningful load.
    """
    from bot.clients.registry import get_lidarr, get_prowlarr, get_radarr, get_sonarr
    from bot.services.health_monitor import HealthMonitor

    interval = 15 * 60

    async def _notify(text: str) -> int:
        return await notify_admins(bot, admin_ids, text, logger)

    async def _build_monitor() -> HealthMonitor:
        clients = {
            "Radarr": await get_radarr(),
            "Sonarr": await get_sonarr(),
            "Prowlarr": await get_prowlarr(),
            "Lidarr": await get_lidarr(),
        }
        # Lidarr is the one optional service among the four (settings.lidarr_enabled);
        # get_lidarr() answers None when it is not configured, and HealthMonitor
        # must not be handed a None "client" to poll.
        clients = {name: client for name, client in clients.items() if client is not None}
        # OBS-02: без админов некому доставлять, и проблема не должна вечно ждать
        # доставки, перепроверяясь каждые две минуты.
        return HealthMonitor(clients, notify=_notify if admin_ids else None, db=db)

    monitor: Optional[HealthMonitor] = None
    structlog.contextvars.bind_contextvars(component="health_watch")
    # NOTIF-09 (audit 2026-09-23): first check a minute after start (not 15),
    # and a quick re-check 2 minutes after a first failure so an outage is
    # confirmed (or dismissed as a blip) without waiting a whole interval.
    delay = _HEALTH_FIRST_CHECK_S
    try:
        while True:
            try:
                await asyncio.sleep(delay)
                # Сборка внутри try: её сбой повторяется, а не убивает задачу молча.
                if monitor is None:
                    monitor = await _build_monitor()
                with background_calls():
                    await monitor.evaluate()
                delay = _HEALTH_RECHECK_S if monitor.needs_recheck else interval
            except asyncio.CancelledError:
                break
            except Exception as e:
                # A probe failure is itself worth knowing about, but not worth
                # a message every 15 minutes — the log carries it.
                logger.warning("health_watch_failed", error=describe_error(e))
    finally:
        structlog.contextvars.unbind_contextvars("component")


#: NOTIF-11: when each chat last got a background message (monotonic time).
_last_sent_at: dict[int, float] = {}
#: One lock per chat (bounded by the handful of users this bot serves).
_chat_send_locks: dict[int, asyncio.Lock] = {}
_notify_db: Optional[Database] = None

#: Minimum gap between two background messages to the same chat. Telegram's
#: per-chat limit is about one message per second; a burst above it earns a
#: RetryAfter (flood control) instead of delivery.
_SAME_CHAT_GAP_S = 1.0

#: LOGIC-08: паузы между попытками при 5xx и сетевой ошибке (всего три попытки).
_SEND_RETRY_PAUSES_S = (2, 5)


async def _send_with_retries(
    bot: Bot,
    chat_id: int,
    text: str,
    reply_markup,
    message_thread_id: Optional[int] = None,
):
    """LOGIC-08: ночные 502 Telegram не должны стоить уведомления.

    Циклы шлют последовательно, поэтому задержка ограничена: 7 с пауз на сообщение
    плюс таймауты самих запросов. Таймаут ответа может повторить уже доставленное
    сообщение: одна копия лучше потерянного уведомления.
    """
    attempt = 0
    kwargs = {"parse_mode": ParseMode.HTML, "reply_markup": reply_markup}
    if message_thread_id:
        kwargs["message_thread_id"] = message_thread_id
    while True:
        try:
            return await bot.send_message(chat_id, text, **kwargs)
        except (TelegramServerError, TelegramNetworkError) as e:
            if attempt >= len(_SEND_RETRY_PAUSES_S):
                structlog.get_logger().warning(
                    "telegram_send_failed",
                    user_id=chat_id,
                    attempts=attempt + 1,
                    error_type=type(e).__name__,
                    error=describe_error(e),
                )
                raise
            await asyncio.sleep(_SEND_RETRY_PAUSES_S[attempt])
            attempt += 1


async def send_telegram(
    bot: Bot,
    chat_id: int,
    text: str,
    reply_markup=None,
    *,
    is_alert: bool = False,
):
    """Send one background notification (HTML) politely.

    Audit 2026-09-23 (NOTIF-11): keeps ≥1 s between messages to the same
    chat inside a burst and, on `TelegramRetryAfter`, sleeps the time
    Telegram asked for and retries once. A second flood error (or any other
    error) propagates to the caller, which logs it per recipient. 5xx and
    network errors are retried first (`_send_with_retries`, LOGIC-08).
    """
    settings = get_settings()
    target_chat_id = settings.notify_chat_id if settings.notify_chat_id else chat_id
    thread_id: Optional[int] = None
    if settings.notify_chat_id:
        tid = settings.alerts_thread_id if is_alert else settings.notify_thread_id
        if tid > 0:
            thread_id = tid

    if _notify_db is not None and _notify_db.is_connected:
        try:
            import html as _html
            import re as _re
            plain = _html.unescape(_re.sub(r"<[^>]+>", "", text or "")).strip()
            lines = [ln.strip() for ln in plain.splitlines() if ln.strip()]
            n_title = lines[0][:200] if lines else "Уведомление"
            n_body = "\n".join(lines[1:])[:500]
            if is_alert:
                n_kind = "alert"
            elif "в библиотеке" in plain.lower():
                n_kind = "library"
            elif "🎵" in plain or "альбом" in plain.lower():
                n_kind = "music"
            else:
                n_kind = "download"
            await _notify_db.add_notification(n_kind, n_title, n_body, "")
        except Exception:
            pass

    # Review round 1: per-chat lock, so two background tasks (library watch,
    # health, qBit) can't both read "last send was long ago" and burst.
    lock = _chat_send_locks.setdefault(target_chat_id, asyncio.Lock())
    async with lock:
        last = _last_sent_at.get(target_chat_id)
        if last is not None:
            wait = _SAME_CHAT_GAP_S - (time.monotonic() - last)
            if wait > 0:
                await asyncio.sleep(wait)
        try:
            try:
                return await _send_with_retries(
                    bot, target_chat_id, text, reply_markup, message_thread_id=thread_id,
                )
            except TelegramBadRequest as e:
                if reply_markup is None:
                    raise
                # Batch E fix 1: a rejected button (e.g. BUTTON_URL_INVALID)
                # must not cost the message itself — send it bare.
                structlog.get_logger().warning(
                    "telegram_markup_rejected", user_id=target_chat_id, error=describe_error(e)
                )
                return await _send_with_retries(
                    bot, target_chat_id, text, None, message_thread_id=thread_id,
                )
            except TelegramRetryAfter as e:
                structlog.get_logger().warning(
                    "telegram_retry_after", user_id=target_chat_id, retry_after=e.retry_after
                )
                await asyncio.sleep(e.retry_after)
                return await _send_with_retries(
                    bot, target_chat_id, text, reply_markup, message_thread_id=thread_id,
                )
        finally:
            _last_sent_at[target_chat_id] = time.monotonic()


#: Batch E fix 1: per chat, no living-message edit before this monotonic
#: time (set from Telegram's RetryAfter).
_edit_not_before: dict[int, float] = {}


async def edit_living_message(
    bot: Bot, chat_id: int, message_id: int, text: str, reply_markup=None,
) -> EditOutcome:
    """Edit one living status message in place (E1, improvements round 2).

    Shares the per-chat lock/gap with ``send_telegram`` so edits and sends to
    one chat never burst. Outcomes for ``LiveStatusService``:
    - "ok" — edited, or Telegram says "message is not modified";
    - "lost" — the message is gone/uneditable or the chat blocked the bot:
      tracking stops silently;
    - "retry" — flood control or a network blip: skip this tick, nothing is
      persisted, the same edit is tried on the next one.
    """
    log = structlog.get_logger()
    notify_chat_id = get_settings().notify_chat_id
    if chat_id > 0 and notify_chat_id:
        chat_id = notify_chat_id
    # Batch E fix 1: inside a flood window, don't even ask (and don't log).
    if time.monotonic() < _edit_not_before.get(chat_id, 0.0):
        return "retry"
    lock = _chat_send_locks.setdefault(chat_id, asyncio.Lock())
    async with lock:
        last = _last_sent_at.get(chat_id)
        if last is not None:
            wait = _SAME_CHAT_GAP_S - (time.monotonic() - last)
            if wait > 0:
                await asyncio.sleep(wait)
        try:
            try:
                await bot.edit_message_text(
                    text=text, chat_id=chat_id, message_id=message_id,
                    parse_mode=ParseMode.HTML, reply_markup=reply_markup,
                )
            except TelegramBadRequest as e:
                if reply_markup is None or "not modified" in str(e).lower():
                    raise
                # A rejected button (BUTTON_URL_INVALID) must not cost the
                # message: edit once more without it.
                log.warning("live_status_markup_rejected", user_id=chat_id, error=describe_error(e))
                await bot.edit_message_text(
                    text=text, chat_id=chat_id, message_id=message_id,
                    parse_mode=ParseMode.HTML, reply_markup=None,
                )
        except TelegramRetryAfter as e:
            _edit_not_before[chat_id] = time.monotonic() + float(e.retry_after)
            log.warning("live_status_retry_after", user_id=chat_id, retry_after=e.retry_after)
            return "retry"
        except TelegramBadRequest as e:
            if "not modified" in str(e).lower():
                return "ok"
            log.info("live_status_message_lost", user_id=chat_id, error=describe_error(e))
            return "lost"
        except TelegramForbiddenError as e:
            log.info("live_status_message_lost", user_id=chat_id, error=describe_error(e))
            return "lost"
        except Exception as e:
            log.warning("live_status_edit_failed", user_id=chat_id, error=describe_error(e))
            return "retry"
        finally:
            _last_sent_at[chat_id] = time.monotonic()
    return "ok"


async def send_library_notification(
    bot: Bot, user_ids: Iterable[int], text: str, logger, *, reply_markup=None, on_sent=None,
) -> int:
    """Deliver one library notification, returning how many recipients took it.

    The outcome is logged on success too, not just on failure: with only
    `library_notify_send_failed`, silence in the log described "delivered" and
    "the watcher never announced anything" equally well, and the question
    "did the user actually get it?" had no answer after the fact (audit
    2026-07-31). Counting per recipient matters because a delivery failure is
    swallowed per user — one blocked chat must not read as a delivery.
    """
    delivered = 0
    failed = 0
    for uid in user_ids:
        try:
            sent = await send_telegram(bot, uid, text, reply_markup=reply_markup)
            delivered += 1
        except Exception as e:
            failed += 1
            logger.warning("library_notify_send_failed", user_id=uid, error=describe_error(e))
            continue
        if on_sent is not None:
            try:
                await on_sent(uid, sent)
            except Exception as e:
                logger.warning("library_notify_after_send_failed", user_id=uid, error=describe_error(e))

    logger.info(
        "library_notify_sent",
        recipients=delivered,
        failed=failed,
        text=" ".join(text.split())[:200],
    )
    return delivered


async def recipient_preferences(db: Database) -> list[tuple[int, UserPreferences]]:
    """Everyone allowed to use the bot, with their preferences (defaults for
    an allowed user who never opened the bot) — the morning digest (E3)
    filters per section itself."""
    settings = get_settings()
    db_user_ids = await db.list_allowed_users()
    candidates = set(settings.allowed_tg_ids) | set(settings.admin_tg_ids) | set(db_user_ids)
    result: list[tuple[int, UserPreferences]] = []
    for uid in sorted(candidates):
        user = await db.get_user(uid)
        result.append((uid, user.preferences if user is not None else UserPreferences()))
    return result


async def notification_recipients(db: Database, category: str) -> list[int]:
    """Everyone allowed to use the bot who has not muted ``category``.

    Audit 2026-09-23 (NOTIF-06): "music" honours
    `UserPreferences.notify_music` ("off" mutes), "library" honours
    `notify_library`. A recipient with no stored user row (allowed but never
    opened the bot) gets the defaults, i.e. both categories on.
    """
    settings = get_settings()
    db_user_ids = await db.list_allowed_users()
    candidates = set(settings.allowed_tg_ids) | set(settings.admin_tg_ids) | set(db_user_ids)
    recipients: list[int] = []
    for uid in sorted(candidates):
        user = await db.get_user(uid)
        if user is not None:
            prefs = user.preferences
            if category == "music" and prefs.notify_music == "off":
                continue
            if category == "library" and not prefs.notify_library:
                continue
        recipients.append(uid)
    return recipients


async def deliver_library_notice(
    bot: Bot,
    db: Database,
    text: str,
    category: str,
    logger,
    *,
    exclude: frozenset[int] = frozenset(),
    provider: Optional[str] = None,
    live: Optional[LiveStatusService] = None,
    retry: Sequence[Any] = (),
) -> int:
    """One `LibraryWatcher` notice to everyone who has not muted ``category``,
    minus ``exclude`` — the chats whose living grab message already said it
    (E1, improvements round 2).

    E2: with the title's ``provider`` id and Emby configured, the notice
    carries «▶️ Смотреть в Emby» when Emby already has the item; otherwise
    each sent notice is handed to ``live`` to get the button in place once
    Emby's scan catches up (a few tries over ~5 min, then silently none).

    M1: ``retry`` offers (`bot.services.music_retry.RetryOffer`) of a music
    summary become its «🔁 Докачать» buttons.
    """
    recipients = [uid for uid in await notification_recipients(db, category) if uid not in exclude]
    if retry:
        from bot.ui.keyboards import Keyboards

        return await send_library_notification(
            bot, recipients, text, logger, reply_markup=Keyboards.music_retry(retry),
        )
    url = await live.emby_url(provider) if live is not None and provider else None
    markup = live.markup_for(url) if live is not None else None
    on_sent = None
    if live is not None and provider and url is None and live.emby_enabled:
        tracker, provider_id = live, provider

        async def on_sent(uid: int, message) -> None:
            await tracker.register_notice(uid, int(message.message_id), text, provider_id, category)
    return await send_library_notification(
        bot, recipients, text, logger, reply_markup=markup, on_sent=on_sent,
    )


async def _build_live_status(bot: Bot, db: Database) -> LiveStatusService:
    """The living-status service (E1) over the registry's singleton clients."""
    from bot.clients.registry import get_emby, get_radarr, get_sonarr

    async def _edit(chat_id: int, message_id: int, text: str, markup=None) -> EditOutcome:
        return await edit_living_message(bot, chat_id, message_id, text, markup)

    settings = get_settings()
    qbittorrent = await get_qbittorrent() if settings.qbittorrent_enabled else None
    emby = await get_emby()
    # Batch E fix 1: an internal EMBY_URL is no valid Telegram button URL.
    base = button_base(settings.emby_public_url, settings.emby_url)
    emby_link = None
    if emby is not None and base:
        client, public_base = emby, base

        async def emby_link(provider_id: str) -> Optional[str]:
            return await client.watch_url(provider_id, public_base=public_base)

    from bot.ui.keyboards import Keyboards

    return LiveStatusService(
        db, _edit, radarr=await get_radarr(), sonarr=await get_sonarr(), qbittorrent=qbittorrent,
        emby_link=emby_link, make_markup=Keyboards.watch_in_emby,
    )


#: How often living status messages are advanced (seconds). Progress edits
#: are throttled to ≥60 s inside the service; an idle tick costs no requests.
_LIVE_STATUS_INTERVAL_S = 30


async def _live_status_watch(live: LiveStatusService, logger) -> None:
    """Drive `LiveStatusService.tick()` forever (E1)."""
    structlog.contextvars.bind_contextvars(component="live_status")
    try:
        while True:
            try:
                await asyncio.sleep(_LIVE_STATUS_INTERVAL_S)
                with background_calls():
                    await live.tick()
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.warning("live_status_watch_failed", error=describe_error(e))
    finally:
        structlog.contextvars.unbind_contextvars("component")


#: How often the digest checks whether today's is due (seconds).
_DIGEST_CHECK_S = 300


async def _digest_watch(bot: Bot, db: Database, logger) -> None:
    """Morning digest (E3): once per local day at DIGEST_HOUR, with catch-up
    after downtime (see `bot.services.digest`)."""
    from zoneinfo import ZoneInfo

    from bot.clients.registry import get_radarr, get_slskd, get_sonarr
    from bot.services.digest import DigestService

    settings = get_settings()
    try:
        tz = ZoneInfo(settings.timezone)
    except Exception:
        logger.warning("digest_bad_timezone", timezone=settings.timezone)
        tz = ZoneInfo("UTC")

    async def _send(uid: int, text: str) -> None:
        await send_telegram(bot, uid, text)

    async def _recipients() -> list[tuple[int, UserPreferences]]:
        return await recipient_preferences(db)

    async def _build_digest() -> DigestService:
        return DigestService(
            db,
            radarr=await get_radarr(),
            sonarr=await get_sonarr(),
            qbittorrent=await get_qbittorrent() if settings.qbittorrent_enabled else None,
            get_slskd=get_slskd,
            recipients=_recipients,
            send=_send,
            tz=tz,
            hour=settings.digest_hour,
        )

    digest: Optional[DigestService] = None
    structlog.contextvars.bind_contextvars(component="digest")
    delay = 60
    try:
        while True:
            try:
                await asyncio.sleep(delay)
                delay = _DIGEST_CHECK_S
                if digest is None:
                    digest = await _build_digest()
                with background_calls():
                    await digest.maybe_send()
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.warning("digest_watch_failed", error=describe_error(e))
    finally:
        structlog.contextvars.unbind_contextvars("component")


#: Сколько остановка ждёт объявления удержанных импортов (секунды).
_LIBRARY_FLUSH_TIMEOUT_S = 5


async def _library_watch(
    bot: Bot, db: Database, logger, live: Optional[LiveStatusService] = None,
) -> None:
    """Announce library imports and finished music downloads.

    qBittorrent's watcher only knows "the torrent finished"; this covers the
    part the user actually waits for — the file being imported into Radarr's
    or Sonarr's library (rollback 2026-08-10, Tasks 14/15) — and music, which
    never had completion notices at all (slskd is a separate client).
    """
    from bot.clients.registry import get_lidarr, get_radarr, get_slskd, get_sonarr
    from bot.services.library_watcher import LibraryWatcher
    from bot.services.music_retry import MusicRetryService

    settings = get_settings()
    interval = max(settings.notify_check_interval, 60)

    async def _notify(text: str, category: str, **extra) -> None:
        await deliver_library_notice(bot, db, text, category, logger, live=live, **extra)

    async def _build_watcher() -> LibraryWatcher:
        return LibraryWatcher(
            await get_radarr(),
            await get_sonarr(),
            notify=_notify,
            get_slskd=get_slskd,
            db=db,
            music_settle_seconds=settings.music_notify_settle_seconds,
            music_stall_seconds=settings.music_notify_stall_seconds,
            poll_interval_seconds=interval,
            live=live,
            # M1: «🔁 Докачать» only where Lidarr gave up (see music_retry).
            music_retry=MusicRetryService(db, get_lidarr).offers,
        )

    watcher: Optional[LibraryWatcher] = None
    structlog.contextvars.bind_contextvars(component="library_watch")
    try:
        while True:
            try:
                await asyncio.sleep(interval)
                if watcher is None:
                    watcher = await _build_watcher()
                with background_calls():
                    await watcher.poll()
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.warning("library_watch_failed", error=describe_error(e))
        if watcher is not None:
            # LOGIC-21: на деплое удержанный пак объявляется сейчас: отметка уже
            # впереди, после рестарта его никто не перечитает. Сроком ограничено,
            # чтобы лежащий Telegram не съел остаток времени на остановку.
            try:
                await asyncio.wait_for(watcher.flush_held(), timeout=_LIBRARY_FLUSH_TIMEOUT_S)
            except Exception as e:
                logger.warning(
                    "library_watch_flush_failed", error=describe_error(e), error_type=type(e).__name__,
                )
    finally:
        structlog.contextvars.unbind_contextvars("component")


#: DB-03: первая чистка и бэкап через минуту после старта, а не через 6 часов:
#: при частых деплоях обслуживание иначе не доживало до своего часа.
_MAINTENANCE_FIRST_S = 60
_MAINTENANCE_INTERVAL_S = 6 * 3600


async def _periodic_cleanup(db: Database, logger, notification_service: Optional[NotificationService] = None) -> None:
    """DB-15: drop stale sessions/searches every 6h instead of only at startup.

    Task F Interface: uses ``Database.run_maintenance(backup=...)`` instead of
    the three separate cleanup_* calls; a VACUUM INTO backup is attempted on
    every cycle.
    OBS-09: also logs a periodic notification_stats summary so the otherwise
    dead get_stats() has an observability payoff.

    Аудит 2026-08-13: флаг был `backup=(cycle % 4 == 0)`, то есть первый бэкап
    случался только после 24 часов НЕПРЕРЫВНОГО аптайма, а каждый `make deploy`
    сбрасывал счётчик — при деплоях чаще раза в сутки бэкапов не было вообще, и
    молча. Теперь бэкап пробуется каждый цикл, а «не чаще раза в сутки»
    обеспечивает сам ``Database._backup``: он идемпотентен по дате и пропускает
    день, для которого файл уже есть.
    """
    delay = _MAINTENANCE_FIRST_S
    structlog.contextvars.bind_contextvars(component="periodic_cleanup")
    cycle = 0
    consecutive_failures = 0
    try:
        while True:
            try:
                await asyncio.sleep(delay)
                delay = _MAINTENANCE_INTERVAL_S
                cycle += 1
                stats = await db.run_maintenance(backup=True)
                if any(stats.values()):
                    logger.info("periodic_cleanup", **stats)

                # Log review 2026-10-10: RSS on every cycle, so a slow leak toward
                # the container's memory limit reads as a trend in the log.
                rss_mb = process_rss_mb()
                if notification_service is not None:
                    logger.info("notification_stats", **notification_service.get_stats(), rss_mb=rss_mb)
                else:
                    logger.info("process_stats", rss_mb=rss_mb)

                if consecutive_failures:
                    logger.info("periodic_cleanup_recovered", after_failures=consecutive_failures)
                    consecutive_failures = 0
            except asyncio.CancelledError:
                break
            except Exception as e:
                consecutive_failures += 1
                # OBS-06: avoid ERROR-spam every cycle — log loudly on the
                # first failure and then every 10th, DEBUG in between.
                if consecutive_failures == 1 or consecutive_failures % 10 == 0:
                    logger.error(
                        "periodic_cleanup_failed",
                        error=describe_error(e),
                        consecutive_failures=consecutive_failures,
                        exc_info=True,
                    )
                else:
                    logger.debug("periodic_cleanup_failed", error=describe_error(e), consecutive_failures=consecutive_failures)
    finally:
        structlog.contextvars.unbind_contextvars("component")


#: Что видит пользователь, когда хендлер упал. Без деталей: текст исключения
#: может нести URL с креденшелами (маскировка в логах есть, но пользователю
#: внутренности сервисов не нужны вовсе).
_UNEXPECTED_ERROR_TEXT = (
    "⚠️ Внутренняя ошибка — запрос не выполнен. Попробуйте ещё раз; "
    "если повторяется, загляните в логи бота."
)


async def handle_unexpected_error(event: ErrorEvent) -> None:
    """Ответить пользователю на необработанное исключение в хендлере.

    Аудит 2026-08-13: у диспетчера не было ни одного обработчика ошибок.
    `LoggingMiddleware` исключение логировал с `exc_info`, так что в логах всё
    было — а пользователь не получал ничего: сообщение молча не приходило, а у
    инлайн-кнопки «часики» крутились до таймаута Telegram. «Бот завис» и «бот
    упал на этом запросе» выглядели одинаково.

    Best-effort и максимально осторожно: это последний рубеж, дальше только
    полёт наружу из `dp.feed_update`, поэтому здесь не имеет права упасть
    ничего — ни разбор апдейта, ни доставка ответа.
    """
    logger = structlog.get_logger()
    update = event.update
    logger.error(
        "unhandled_handler_error",
        update_id=getattr(update, "update_id", None),
        error=describe_error(event.exception),
        exc_info=event.exception,
    )

    try:
        callback = getattr(update, "callback_query", None)
        if callback is not None:
            # Сначала снять «часики» — это то, что видно пользователю сразу.
            await callback.answer(_UNEXPECTED_ERROR_TEXT, show_alert=True)
            return

        message = getattr(update, "message", None)
        if message is not None:
            await message.answer(_UNEXPECTED_ERROR_TEXT)
    except Exception as e:
        # Пользователь мог заблокировать бота, колбэк — протухнуть. Логируем и
        # выходим: обработчик ошибок, роняющий диспетчер, хуже отсутствующего.
        logger.warning("error_reply_failed", error=describe_error(e))


def register_error_handler(dp: Dispatcher) -> None:
    """Проводка обработчика ошибок. Отдельной функцией — чтобы регистрацию
    можно было проверить тестом, а не полагаться на глаз в `main()`."""
    dp.errors.register(handle_unexpected_error)


def build_dispatcher(
    db: Database,
    notification_service: Optional[NotificationService] = None,
) -> Dispatcher:
    """Вся проводка диспетчера: middleware, роутеры, обработчик ошибок.

    Отдельной функцией, чтобы e2e-тесты гоняли ту же проводку, что и `main()`,
    а не её копию. Жизненный цикл (startup/shutdown, фоновые задачи) остаётся в
    `main()`: здесь только то, что обрабатывает апдейты.
    """
    dp = Dispatcher()

    # Setup middleware (order matters: logging -> rate limit -> auth)
    dp.message.middleware(LoggingMiddleware())
    dp.callback_query.middleware(LoggingMiddleware())
    rate_limiter = RateLimitMiddleware()
    dp.message.middleware(rate_limiter)
    dp.callback_query.middleware(rate_limiter)
    dp.message.middleware(AuthMiddleware(db))
    dp.callback_query.middleware(AuthMiddleware(db))
    # Audit UI-19: buttons under messages >48 h old get an answer, not a spinner.
    dp.callback_query.middleware(StaleMessageMiddleware())

    # Setup routers
    dp.include_router(setup_routers())

    # Последний рубеж: упавший хендлер не должен оставлять пользователя без
    # ответа (аудит 2026-08-13).
    register_error_handler(dp)

    # DB-04/BUG-15: exposed to handlers (bot/handlers/users.py) as the
    # `notification_service` kwarg so /adduser and /deluser can
    # subscribe/unsubscribe at runtime, matching on_startup's env+DB
    # subscription. None when qBittorrent isn't configured — handlers
    # must treat that as "no-op, not an error". Workflow data доходит до
    # хендлеров и из start_polling, и из feed_update.
    dp["notification_service"] = notification_service

    return dp


def _spawn_background(coro, name: str) -> asyncio.Task:
    """Запустить фоновый цикл. Файл живости остаётся свежим и при мёртвом цикле,
    поэтому его смерть видна только в журнале."""
    task = asyncio.create_task(coro, name=name)
    task.add_done_callback(log_background_task_end)
    structlog.get_logger().info("background_task_started", task=name)
    return task


async def _cancel_background_tasks(tasks) -> None:
    """BUG-R6-01: cancel background tasks and WAIT for them to unwind.

    `task.cancel()` only schedules the CancelledError — it returns before the
    task has run its `finally` blocks. Shutting down right after meant the
    liveness/cleanup tasks were still pending when the loop closed, producing
    "Task was destroyed but it is pending!" and skipping their cleanup (e.g.
    `unbind_contextvars`). Exceptions raised while unwinding are swallowed:
    shutdown must not fail because a background task misbehaved on the way out.
    Their logging is `log_background_task_end`'s: see `_spawn_background`.
    """
    pending = [t for t in tasks if t is not None]
    for task in pending:
        task.cancel()
    for task in pending:
        try:
            await task
        except (asyncio.CancelledError, Exception):  # noqa: B014 -- explicit: nothing may escape shutdown
            pass


async def on_shutdown(
    bot: Bot,
    db: Database,
    notification_service: Optional[NotificationService],
    background_tasks: Iterable[Optional[asyncio.Task]] = (),
) -> None:
    """Shutdown handler."""
    logger = structlog.get_logger()
    logger.info("Bot shutting down...")

    # BUG-09: сначала задачи, потом всё, чем они пользуются. aiogram вызывает этот
    # обработчик внутри start_polling, то есть раньше `finally` в main(): иначе
    # фоновый цикл на каждом деплое бьётся в закрытые БД и клиенты.
    await _cancel_background_tasks(background_tasks)

    try:
        # Stop notification service. OBS-07 (2026-07-30): `stop()` already logs
        # "Notification service stopped" — the same duplicate that was removed from
        # the startup path was still here, so every shutdown logged it twice.
        if notification_service:
            await notification_service.stop()

        # RACE-05: the qBittorrent client used by the notification service is the
        # registry singleton, so close_all_clients() below closes it exactly once.
        # Close all singleton clients from registry
        await close_all_clients()
    finally:
        # Незакрытая БД держит процесс: поток aiosqlite не демон.
        await db.close()


async def main() -> None:
    """Main function to run the bot."""
    # Load settings
    settings = get_settings()

    # Setup logging
    setup_logging(settings.log_level, settings.log_format)

    logger = structlog.get_logger()
    logger.info("Starting TG_arr bot...", timezone=settings.timezone)

    # Validate settings
    if not settings.allowed_tg_ids and not settings.admin_tg_ids:
        logger.error(
            "No allowed users configured. Set ALLOWED_TG_IDS or ADMIN_TG_IDS environment variable.",
            allowed_tg_ids_raw=os.getenv("ALLOWED_TG_IDS"),
            admin_tg_ids_raw=os.getenv("ADMIN_TG_IDS"),
        )
        sys.exit(1)

    # Initialize database
    db = Database(settings.database_path)
    # Поток aiosqlite не демон: пока соединение открыто, процесс не завершится, и
    # контейнер при сбое старта висел бы вместо перезапуска. `close()` безопасен
    # повторно, но вызывается только для незакрытой базы: обычно её закрыл shutdown.
    try:
        await db.connect()
        await _serve(settings, db, logger)
    except Exception as e:
        logger.error("Bot crashed", error=describe_error(e), exc_info=True)
        raise
    finally:
        if db.is_connected:
            await db.close()


async def _run_webhook_server(
    bot: Bot,
    dp: Dispatcher,
    settings,
    db: Database,
    notification_service: Optional[NotificationService],
    logger,
) -> None:
    """Serve forwarded Telegram updates via aiohttp instead of polling getUpdates."""
    from aiohttp import web

    pending_tasks: set[asyncio.Task] = set()
    secret = settings.webhook_secret or ""

    async def handle_health(_request: web.Request) -> web.Response:
        return web.json_response({"ok": True, "mode": "webhook"})

    async def handle_webhook(request: web.Request) -> web.Response:
        if secret:
            got = request.headers.get("X-Telegram-Bot-Api-Secret-Token", "")
            if not hmac.compare_digest(got, secret):
                return web.Response(status=401, text="unauthorized")
        try:
            payload = await request.json()
        except Exception:
            return web.Response(status=400, text="invalid json")
        if not isinstance(payload, dict):
            return web.Response(status=400, text="invalid payload")

        async def _dispatch() -> None:
            try:
                await dp.feed_raw_update(bot, payload)
            except Exception as e:
                logger.warning("webhook_update_failed", error=describe_error(e))

        task = asyncio.create_task(_dispatch())
        pending_tasks.add(task)
        task.add_done_callback(pending_tasks.discard)
        return web.json_response({"ok": True})

    app = web.Application(client_max_size=4 * 1024 * 1024)
    app.router.add_get("/healthz", handle_health)
    app.router.add_post("/tg/webhook", handle_webhook)
    from bot.webapp_api import register_webapp_routes
    register_webapp_routes(app, db, settings, logger)

    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, host="0.0.0.0", port=settings.webhook_listen_port)
    await site.start()
    await on_startup(bot, db, notification_service)

    stop_event = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop_event.set)
        except NotImplementedError:
            pass

    logger.info("Webhook server listening", port=settings.webhook_listen_port)
    try:
        await stop_event.wait()
    finally:
        for task in list(pending_tasks):
            task.cancel()
        if pending_tasks:
            await asyncio.gather(*pending_tasks, return_exceptions=True)
        await runner.cleanup()


async def _serve(settings, db: Database, logger) -> None:
    """Всё после подключения к базе: бот, фоновые циклы, polling и уборка."""
    global _notify_db
    _notify_db = db
    # Заполняется ниже, когда задачи созданы; обработчик сработает только после этого.
    background_tasks: list[asyncio.Task] = []
    notification_service: Optional[NotificationService] = None
    shutdown_done = False

    # Initialize bot
    bot = Bot(
        token=settings.telegram_bot_token,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )

    async def _on_shutdown(*_: object, **__: object) -> None:
        nonlocal shutdown_done
        shutdown_done = True
        await on_shutdown(bot, db, notification_service, background_tasks)

    try:
        # E1 (improvements round 2): one living status message per bot grab.
        live = await _build_live_status(bot, db)

        # Initialize qBittorrent client and notification service if configured
        if settings.qbittorrent_enabled:
            logger.info("qBittorrent integration enabled", url=settings.qbittorrent_url)
            # RACE-05: reuse the registry's qBittorrent singleton (the same client
            # the download handlers use) instead of constructing a second one, so
            # there is ONE qBittorrent client / auth session. Its lifecycle is owned
            # by the registry — close_all() handles shutdown.
            qbittorrent = await get_qbittorrent()

            # OBS-03: return bool instead of swallowing silently — the previous
            # version caught every exception and returned None, which made
            # NotificationService._notify_completion's "Sent completion
            # notification" INFO log fire unconditionally, even when delivery
            # failed (blocked bot, flood limit, etc).
            async def send_notification(user_id: int, message: str) -> bool:
                try:
                    await send_telegram(bot, user_id, message)
                    return True
                except Exception as e:
                    logger.warning(
                        "Failed to send notification",
                        user_id=user_id,
                        error=describe_error(e),
                    )
                    return False

            if qbittorrent is not None:
                notification_service = NotificationService(
                    qbittorrent, send_notification, exclude_chats=live.owner_chats,
                    claim_direct_chats=live.claim_direct_chats, db=db,
                )
        else:
            logger.info("qBittorrent integration disabled")

        # Initialize dispatcher
        dp = build_dispatcher(db, notification_service)

        # Register startup/shutdown handlers
        async def _on_startup(*_: object, **__: object) -> None:
            await on_startup(bot, db, notification_service)

        dp.startup.register(_on_startup)
        dp.shutdown.register(_on_shutdown)

        # SEC-14 / DEPLOY-04: liveness touch-file for Docker HEALTHCHECK.
        # The Dockerfile healthcheck looks for /tmp/tgarr-alive modified within
        # the last 2 minutes; we refresh it every 30s while the event loop is
        # healthy. Verify manually with: `docker kill --signal=SIGSTOP <cid>` →
        # container must flip to `unhealthy` within ~2 min.
        async def _liveness_touch() -> None:
            while True:
                try:
                    Path("/tmp/tgarr-alive").touch()
                except Exception:
                    # swallow — touch failure must not kill the bot
                    pass
                await asyncio.sleep(30)

        background_tasks.extend([
            _spawn_background(_liveness_touch(), "liveness"),
            _spawn_background(_periodic_cleanup(db, logger, notification_service), "cleanup"),
            _spawn_background(
                _health_watch(bot, sorted(set(settings.admin_tg_ids)), logger, db), "health_watch",
            ),
            _spawn_background(_library_watch(bot, db, logger, live), "library_watch"),
            _spawn_background(_live_status_watch(live, logger), "live_status"),
            _spawn_background(_digest_watch(bot, db, logger), "digest"),
        ])

        faulthandler.enable()
        threading.Thread(
            target=_liveness_watchdog,
            daemon=True,
            name="liveness-watchdog",
        ).start()
        logger.info("background_task_started", task="watchdog")

        if settings.webhook_listen_port > 0:
            await _run_webhook_server(bot, dp, settings, db, notification_service, logger)
        else:
            # Start polling
            logger.info("Starting polling...")
            await dp.start_polling(
                bot,
                # Накопившиеся за простой апдейты обрабатываются намеренно: запрос,
                # отправленный во время 40-секундного деплоя, не должен пропасть.
                allowed_updates=["message", "callback_query"],
            )
    finally:
        # BUG-R6-01: await the cancellation instead of firing and forgetting.
        # Обычно всё уже убрал on_shutdown (BUG-09). Здесь страховка на случай, когда
        # shutdown не сработал: aiogram зовёт startup вне своего try, и сбой в нём
        # оставил бы работающими задачи, клиентов и базу.
        try:
            if not shutdown_done:
                await on_shutdown(bot, db, notification_service, background_tasks)
        finally:
            await bot.session.close()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
