"""Application configuration using pydantic-settings."""

import warnings
from functools import lru_cache
from typing import Annotated, Literal, Optional

from pydantic import Field, ValidationInfo, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
        # DEPLOY-01: Compose передаёт каждую `${X:-}` как пустую строку, а не
        # как «нет переменной» — без этого пустые LIDARR_URL/SLSKD_URL и т.п.
        # включали интеграции (`*_enabled` читали `is not None`), и вызовы
        # падали с UnsupportedProtocol. Пустое значение = «не задано»: у
        # необязательных полей остаётся умолчание, а у обязательных
        # (TELEGRAM_BOT_TOKEN, *_URL, *_API_KEY) старт падает с «field required».
        env_ignore_empty=True,
    )

    # Telegram
    telegram_bot_token: str = Field(..., min_length=1, description="Telegram bot token from @BotFather")
    # NoDecode: skip pydantic-settings' JSON parsing so "1,2" stays a string
    # for our comma-separated validator below (see BUG fix for ValidationError
    # on pydantic-settings >= 2.13).
    allowed_tg_ids: Annotated[list[int], NoDecode] = Field(
        default_factory=list, description="Allowed Telegram user IDs"
    )
    admin_tg_ids: Annotated[list[int], NoDecode] = Field(
        default_factory=list, description="Admin Telegram user IDs"
    )

    # Optional HTTP webhook mode (for unified bot forwarding from HomeDashboard).
    # When 0 (default), TG_arr runs normal getUpdates polling.
    webhook_listen_port: int = Field(
        default=0, ge=0, le=65535, description="HTTP webhook listen port (0 = polling mode)"
    )
    webhook_secret: str = Field(
        default="", description="Expected X-Telegram-Bot-Api-Secret-Token header for webhook mode"
    )

    # Optional supergroup topic routing for background notifications.
    notify_chat_id: int = Field(
        default=0, description="Override chat_id for background notifications (0 = user DM)"
    )
    notify_thread_id: int = Field(
        default=0, ge=0, description="Forum topic thread_id for media notifications"
    )
    alerts_thread_id: int = Field(
        default=0, ge=0, description="Forum topic thread_id for health alerts"
    )

    # Optional Media Mini App + Seerr integration
    seerr_url: Optional[str] = Field(default=None, description="Seerr base URL (e.g. http://127.0.0.1:5055)")
    seerr_api_key: Optional[str] = Field(default=None, description="Seerr API key")
    webapp_token: str = Field(default="", description="Optional Bearer fallback token for Media Mini App")

    @property
    def seerr_enabled(self) -> bool:
        return bool(self.seerr_url and self.seerr_api_key)

    # Prowlarr — release search across every configured indexer.
    prowlarr_url: str = Field(..., min_length=1, description="Prowlarr base URL")
    prowlarr_api_key: str = Field(..., min_length=1, description="Prowlarr API key")
    # A search fans out to every indexer. RuTracker sits behind Cloudflare and
    # answers 521/522 under load, so 25s (the pre-migration default) timed out
    # routinely — raised to 45s in round 4 and kept here as the code default.
    prowlarr_search_timeout: float = Field(
        default=45.0, ge=5.0, le=120.0, description="Prowlarr search timeout in seconds"
    )
    prowlarr_search_retries: int = Field(
        default=1, ge=0, le=3,
        description="Extra attempts on a Prowlarr timeout (0=none, 1=one retry). "
                    "A flaky tracker often succeeds on the second attempt.",
    )

    # Radarr — movie catalog.
    radarr_url: str = Field(..., min_length=1, description="Radarr base URL")
    radarr_api_key: str = Field(..., min_length=1, description="Radarr API key")

    # Sonarr — series and anime catalog (anime is seriesType=anime, not a
    # separate service: the live Sonarr holds both in the same root folders).
    sonarr_url: str = Field(..., min_length=1, description="Sonarr base URL")
    sonarr_api_key: str = Field(..., min_length=1, description="Sonarr API key")

    # Audit 2026-09-23 GRAB-06: quality profile for a user who has not picked
    # one in /settings. Unset → a profile named like 4K/2160, else the first
    # one (with a warning in /settings — the first is often "Any").
    radarr_default_profile_id: Optional[int] = Field(
        default=None, ge=1, description="Radarr quality profile for users without a preference",
    )
    sonarr_default_profile_id: Optional[int] = Field(
        default=None, ge=1, description="Sonarr quality profile for users without a preference",
    )

    # Lidarr (optional, music)
    lidarr_url: Optional[str] = Field(default=None, description="Lidarr base URL")
    lidarr_api_key: Optional[str] = Field(default=None, description="Lidarr API key")

    # slskd (optional, Soulseek) — the download client behind Lidarr, also
    # usable directly from the bot for album/track searches Lidarr can't express.
    slskd_url: Optional[str] = Field(default=None, description="slskd base URL")
    slskd_api_key: Optional[str] = Field(default=None, description="slskd API key (X-API-KEY)")
    slskd_timeout: float = Field(default=30.0, ge=5.0, description="slskd request timeout in seconds")
    slskd_search_timeout: float = Field(
        default=25.0, ge=5.0, le=120.0,
        description="How long to wait for a Soulseek search to gather responses (seconds)",
    )

    # Navidrome (optional) — read-only "is this already in the library?" probe
    # so the bot doesn't queue a duplicate album.
    navidrome_url: Optional[str] = Field(default=None, description="Navidrome base URL")
    navidrome_username: Optional[str] = Field(default=None, description="Navidrome username")
    navidrome_password: Optional[str] = Field(default=None, description="Navidrome password")
    navidrome_timeout: float = Field(default=15.0, ge=5.0, description="Navidrome request timeout in seconds")

    # Deezer (optional, public API for music trending/discovery — no key required)
    deezer_enabled: bool = Field(default=True, description="Enable Deezer public API for music trending")

    # qBittorrent (optional)
    qbittorrent_url: Optional[str] = Field(default=None, description="qBittorrent Web UI URL")
    qbittorrent_username: str = Field(default="admin", description="qBittorrent username")
    qbittorrent_password: Optional[str] = Field(default=None, description="qBittorrent password")
    qbittorrent_timeout: float = Field(default=30.0, ge=5.0, description="qBittorrent request timeout in seconds")

    # Emby (optional)
    emby_url: Optional[str] = Field(default=None, description="Emby server URL")
    emby_api_key: Optional[str] = Field(default=None, description="Emby API key")
    emby_timeout: float = Field(default=30.0, ge=5.0, description="Emby request timeout in seconds")
    # Improvements round 2 (E2): what the «▶️ Смотреть в Emby» button opens —
    # EMBY_URL is often an internal address a phone can't reach.
    emby_public_url: Optional[str] = Field(
        default=None, description="Public Emby base URL for watch links (empty → EMBY_URL)"
    )

    # TorrServer (optional) — streaming contour: "watch now" instead of
    # "have it in the library". Deliberately its own search/add path.
    torrserver_url: Optional[str] = Field(default=None, description="TorrServer base URL")
    torrserver_username: Optional[str] = Field(default=None, description="TorrServer basic-auth user")
    torrserver_password: Optional[str] = Field(default=None, description="TorrServer basic-auth password")
    torrserver_timeout: float = Field(default=30.0, ge=5.0, description="TorrServer request timeout in seconds")
    # A torznab search fans out to every configured Prowlarr indexer, so it is
    # far slower than the plain API calls — same split as prowlarr_search_timeout.
    torrserver_search_timeout: float = Field(
        default=60.0, ge=10.0, le=300.0, description="TorrServer torznab search timeout (seconds)"
    )
    # How long to wait for a freshly added torrent to report its files. Without
    # them the Emby sync would publish an empty release.
    torrserver_metadata_timeout: float = Field(
        default=30.0, ge=5.0, le=180.0, description="How long to wait for torrent metadata (seconds)"
    )

    # Emby sync hook on Homeserver — the bot's container has neither ssh nor
    # curl, so the forced `.strm` sync is reached over HTTP.
    emby_sync_hook_url: Optional[str] = Field(default=None, description="Emby sync hook base URL")
    emby_sync_hook_token: Optional[str] = Field(default=None, description="Emby sync hook token")
    emby_sync_hook_timeout: float = Field(
        default=90.0, ge=5.0, le=600.0, description="Emby sync hook timeout (seconds)"
    )

    # TMDb (optional, for trending/popular content)
    tmdb_api_key: Optional[str] = Field(default=None, description="TMDb API key (v3) for trending/popular content")
    tmdb_language: str = Field(default="ru-RU", description="TMDb language for content (ru-RU, en-US, etc.)")
    tmdb_proxy_url: Optional[str] = Field(default=None, description="HTTP proxy URL for TMDb requests (e.g. http://vps:8899)")

    # Notifications
    notify_download_complete: bool = Field(default=True, description="Notify when download completes")
    notify_admins_on_start: bool = Field(
        default=True,
        description="Send admins a 'bot is up' card on startup (matches the other bots' behaviour)",
    )
    notify_check_interval: int = Field(default=60, ge=10, le=3600, description="Check interval for notifications (seconds)")
    # Audit 2026-09-23 (NOTIF-01): music is announced once per album, after
    # the batch has been quiet for `settle` seconds; a batch with tracks
    # still queued after `stall` seconds of silence gets a partial summary.
    music_notify_settle_seconds: int = Field(
        default=300, ge=0, description="Quiet time before an album summary is sent (seconds)"
    )
    music_notify_stall_seconds: int = Field(
        default=3600, ge=60, description="Quiet time after which a stuck album gets a partial summary (seconds)"
    )
    # Audit 2026-09-23 (NOTIF-07): qBittorrent categories whose torrents are
    # imported by Radarr/Sonarr. Their completion is announced once, by
    # library_watch («в библиотеке»), so the qBit "download finished" message
    # is skipped for them. The bot itself adds with "radarr"/"tv-sonarr"
    # (`bot.services.add_service._QBIT_CATEGORIES`).
    arr_torrent_categories: str = Field(
        default="radarr,tv-sonarr,sonarr",
        description="Comma-separated qBittorrent categories owned by Radarr/Sonarr",
    )

    @property
    def arr_torrent_category_set(self) -> set[str]:
        return {c.strip() for c in self.arr_torrent_categories.split(",") if c.strip()}

    # Improvements round 2 (E3): local hour (TIMEZONE) of the morning digest.
    digest_hour: int = Field(default=9, ge=0, le=23, description="Local hour of the morning digest")

    # Optional
    timezone: str = Field(default="Europe/Moscow", description="Timezone for timestamps")
    log_level: str = Field(default="INFO", description="Logging level")
    # OBS-13: rendering format is independent of verbosity — LOG_LEVEL=DEBUG in
    # prod must not silently switch the log stream to non-JSON ConsoleRenderer.
    log_format: Literal["json", "console"] = Field(
        default="json", description="Log rendering format (json for prod/docker logs, console for local dev)"
    )
    database_path: str = Field(default="data/bot.db", description="SQLite database path")
    auto_grab_score_threshold: int = Field(
        default=80, ge=0, le=100, description="Score threshold for auto-grab suggestion"
    )

    # HTTP client settings
    http_timeout: float = Field(default=30.0, description="HTTP request timeout in seconds")

    # Pagination
    results_per_page: int = Field(default=5, ge=1, le=10, description="Search results per page")

    @field_validator("allowed_tg_ids", "admin_tg_ids", mode="before")
    @classmethod
    def parse_comma_separated_ids(cls, v: str | list[int] | None) -> list[int]:
        """Parse comma-separated string of IDs into list of integers."""
        if v is None or v == "":
            return []
        # pydantic-settings may JSON-decode env values; "123" becomes int(123).
        # Also avoid treating booleans as integers.
        if isinstance(v, bool):
            return []
        if isinstance(v, int):
            return [v]
        if isinstance(v, list):
            return v
        if isinstance(v, str):
            ids = []
            for x in v.split(","):
                x = x.strip()
                if x:
                    try:
                        ids.append(int(x))
                    except ValueError:
                        raise ValueError(f"Некорректный Telegram ID: {x!r}. Должно быть целое число.")
            return ids
        return []

    @field_validator("prowlarr_url", "radarr_url", "sonarr_url", mode="after")
    @classmethod
    def strip_trailing_slash(cls, v: str) -> str:
        """Remove trailing slash from URLs."""
        return v.rstrip("/")

    @field_validator(
        "qbittorrent_url", "emby_url", "lidarr_url", "slskd_url", "navidrome_url",
        "torrserver_url", "emby_sync_hook_url", "emby_public_url", "seerr_url", mode="after",
    )
    @classmethod
    def strip_trailing_slash_optional(cls, v: Optional[str]) -> Optional[str]:
        """Remove trailing slash from optional URLs."""
        if v is not None:
            return v.rstrip("/")
        return v

    @field_validator(
        "torrserver_url", "torrserver_username", "torrserver_password",
        "emby_sync_hook_url", "emby_sync_hook_token", "emby_public_url",
        "lidarr_url", "lidarr_api_key", "slskd_url", "slskd_api_key",
        "navidrome_url", "navidrome_username", "navidrome_password",
        "qbittorrent_url", "qbittorrent_password", "emby_url", "emby_api_key",
        "tmdb_api_key", "tmdb_proxy_url", mode="before",
    )
    @classmethod
    def _empty_ts_field_is_unset(cls, v: Optional[str]) -> Optional[str]:
        """Compose passes ``TORRSERVER_URL: ${TORRSERVER_URL:-}`` — with the
        var unset in the shell/host env, Compose injects an *empty string*,
        not "absence". DEPLOY-01: с `env_ignore_empty=True` в model_config
        пустое значение из окружения/.env до валидаторов не доходит вовсе, но
        значение из одних пробелов (`LIDARR_URL=" "`) `env_ignore_empty` не
        ловит — его, как и пустую строку, переданную напрямую
        (`Settings(torrserver_url="")`), превращает в None этот валидатор.
        Список — все необязательные URL и ключи интеграций.
        """
        if isinstance(v, str) and not v.strip():
            return None
        return v

    @field_validator("radarr_default_profile_id", "sonarr_default_profile_id", mode="before")
    @classmethod
    def _empty_profile_id_is_unset(cls, v: object) -> object:
        """Compose passes ``RADARR_DEFAULT_PROFILE_ID: ${RADARR_DEFAULT_PROFILE_ID:-}``
        — unset on the host, that is an empty string, which ``Optional[int]``
        would reject and stop the bot. Same idea as ``_empty_ts_field_is_unset``
        (final review 2026-09-24)."""
        if isinstance(v, str) and not v.strip():
            return None
        return v

    @field_validator(
        "music_notify_settle_seconds", "music_notify_stall_seconds", "arr_torrent_categories",
        "digest_hour", mode="before",
    )
    @classmethod
    def _empty_tuning_value_is_default(cls, v: object, info: ValidationInfo) -> object:
        """An empty ``${X:-}`` from Compose means "not set" — use the field's
        default instead of failing int parsing (or, for the categories,
        silently turning the NOTIF-07 skip rule off)."""
        if isinstance(v, str) and not v.strip() and info.field_name is not None:
            return cls.model_fields[info.field_name].default
        return v

    @model_validator(mode="after")
    def _warn_on_inconsistent_integration_config(self) -> "Settings":
        """LOGIC-09: half-configured integrations fail silently (`*_enabled`
        properties just go False) — an operator with a typo'd env var gets no
        signal beyond "why doesn't Lidarr search work". These are warnings,
        not ValueErrors: an inconsistent optional integration must not stop
        the bot from starting (structlog isn't configured yet at this stage,
        so we use the stdlib `warnings` module).
        """
        if (self.lidarr_url is None) != (self.lidarr_api_key is None):
            warnings.warn(
                "Lidarr partially configured: both LIDARR_URL and LIDARR_API_KEY "
                "are required — Lidarr integration will stay disabled.",
                stacklevel=2,
            )
        if (self.emby_url is None) != (self.emby_api_key is None):
            warnings.warn(
                "Emby partially configured: both EMBY_URL and EMBY_API_KEY are "
                "required — Emby integration will stay disabled.",
                stacklevel=2,
            )
        if (self.slskd_url is None) != (self.slskd_api_key is None):
            warnings.warn(
                "slskd partially configured: both SLSKD_URL and SLSKD_API_KEY "
                "are required — Soulseek search will stay disabled.",
                stacklevel=2,
            )
        if self.navidrome_url is not None and not self.navidrome_enabled:
            warnings.warn(
                "Navidrome partially configured: NAVIDROME_URL, NAVIDROME_USERNAME "
                "and NAVIDROME_PASSWORD are all required — the "
                "'already in library' check will stay disabled.",
                stacklevel=2,
            )
        if (self.qbittorrent_url is None) != (self.qbittorrent_password is None):
            warnings.warn(
                "qBittorrent partially configured: both QBITTORRENT_URL and "
                "QBITTORRENT_PASSWORD are required — qBittorrent integration "
                "will stay disabled.",
                stacklevel=2,
            )
        if self.notify_download_complete and not self.qbittorrent_enabled:
            warnings.warn(
                "NOTIFY_DOWNLOAD_COMPLETE=true but qBittorrent is not fully "
                "configured — download-completion notifications will never fire.",
                stacklevel=2,
            )
        ts_parts = (self.torrserver_url, self.torrserver_username, self.torrserver_password)
        if any(p is not None for p in ts_parts) and not self.torrserver_enabled:
            warnings.warn(
                "TorrServer partially configured: TORRSERVER_URL, TORRSERVER_USERNAME "
                "and TORRSERVER_PASSWORD are all required — the TorrServer section "
                "will stay disabled.",
                stacklevel=2,
            )
        if (self.emby_sync_hook_url is None) != (self.emby_sync_hook_token is None):
            warnings.warn(
                "Emby sync hook partially configured: both EMBY_SYNC_HOOK_URL and "
                "EMBY_SYNC_HOOK_TOKEN are required.",
                stacklevel=2,
            )
        if self.torrserver_enabled and not self.emby_sync_hook_enabled:
            warnings.warn(
                "TorrServer настроен без хука синхронизации: раздачи будут "
                "добавляться, но в Emby попадут только штатной задачей раз в "
                "10 минут.",
                stacklevel=2,
            )
        return self

    @property
    def qbittorrent_enabled(self) -> bool:
        """Check if qBittorrent integration is configured."""
        return self.qbittorrent_url is not None and self.qbittorrent_password is not None

    @property
    def emby_enabled(self) -> bool:
        """Check if Emby integration is configured."""
        return self.emby_url is not None and self.emby_api_key is not None

    @property
    def torrserver_enabled(self) -> bool:
        """Check if TorrServer integration is configured."""
        return (
            self.torrserver_url is not None
            and self.torrserver_username is not None
            and self.torrserver_password is not None
        )

    @property
    def emby_watch_base(self) -> Optional[str]:
        """Base of «▶️ Смотреть в Emby» links: EMBY_PUBLIC_URL, else EMBY_URL."""
        return self.emby_public_url or self.emby_url

    @property
    def emby_sync_hook_enabled(self) -> bool:
        """Check if the forced Emby sync hook is configured."""
        return self.emby_sync_hook_url is not None and self.emby_sync_hook_token is not None

    @property
    def tmdb_enabled(self) -> bool:
        """Check if TMDb integration is configured."""
        return self.tmdb_api_key is not None

    @property
    def lidarr_enabled(self) -> bool:
        """Check if Lidarr integration is configured."""
        return self.lidarr_url is not None and self.lidarr_api_key is not None

    @property
    def slskd_enabled(self) -> bool:
        """Check if slskd (Soulseek) integration is configured."""
        return self.slskd_url is not None and self.slskd_api_key is not None

    @property
    def navidrome_enabled(self) -> bool:
        """Check if Navidrome integration is configured."""
        return (
            self.navidrome_url is not None
            and self.navidrome_username is not None
            and self.navidrome_password is not None
        )

    @property
    def music_enabled(self) -> bool:
        """Whether any music backend is usable at all."""
        return self.lidarr_enabled or self.slskd_enabled

    def is_user_allowed(self, user_id: int) -> bool:
        """Check if user is in the allowlist."""
        return user_id in self.allowed_tg_ids or user_id in self.admin_tg_ids

    def is_admin(self, user_id: int) -> bool:
        """Check if user is an admin."""
        return user_id in self.admin_tg_ids


@lru_cache
def get_settings() -> Settings:
    """Get cached settings instance."""
    # Every field is populated from the environment/.env by pydantic-settings;
    # mypy only sees the model signature and thinks they are missing.
    return Settings()  # type: ignore[call-arg]
