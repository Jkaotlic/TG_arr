"""Authentication helpers for the TG_arr Media Mini App."""

import hashlib
import hmac
import json
import time
from typing import Any, Optional
from urllib.parse import parse_qsl

from aiohttp import web


def verify_telegram_init_data(
    init_data: str,
    bot_token: str,
    *,
    max_age_sec: int = 86400,
    now_ts: Optional[float] = None,
) -> Optional[dict[str, Any]]:
    """Validate Telegram WebApp initData HMAC-SHA256 signature and freshness."""
    raw = (init_data or "").strip()
    if not raw or not bot_token:
        return None
    try:
        pairs = parse_qsl(raw, keep_blank_values=True, strict_parsing=False)
    except Exception:
        return None
    data: dict[str, str] = {}
    got_hash = ""
    for k, v in pairs:
        if k == "hash":
            got_hash = v
        else:
            data[k] = v
    if not got_hash or "auth_date" not in data:
        return None

    try:
        auth_date = int(data["auth_date"])
    except (TypeError, ValueError):
        return None
    now = time.time() if now_ts is None else now_ts
    if auth_date > now + 300 or (max_age_sec > 0 and now - auth_date > max_age_sec):
        return None

    check_string = "\n".join(f"{k}={data[k]}" for k in sorted(data))
    secret_key = hmac.new(b"WebAppData", bot_token.encode("utf-8"), hashlib.sha256).digest()
    expected_hash = hmac.new(secret_key, check_string.encode("utf-8"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected_hash, got_hash):
        return None

    user_raw = data.get("user")
    if not user_raw:
        return None
    try:
        user = json.loads(user_raw)
    except Exception:
        return None
    if not isinstance(user, dict) or not isinstance(user.get("id"), int):
        return None
    return user


async def authenticate_request(request: web.Request, settings, db) -> Optional[dict[str, Any]]:
    """Authenticate a Mini App API request via X-Telegram-Init-Data or Bearer token."""
    init_data = request.headers.get("X-Telegram-Init-Data", "").strip()
    if init_data:
        user = verify_telegram_init_data(init_data, settings.telegram_bot_token)
        if user is None:
            return None
        uid = int(user["id"])
        allowed = settings.is_user_allowed(uid)
        if not allowed and db is not None:
            try:
                allowed = await db.is_allowed_in_db(uid)
            except Exception:
                allowed = False
        if not allowed:
            return None
        return {
            "id": uid,
            "first_name": user.get("first_name") or "",
            "username": user.get("username") or "",
            "is_admin": bool(settings.is_admin(uid)),
            "via": "telegram",
        }

    webapp_token = (getattr(settings, "webapp_token", "") or "").strip()
    if webapp_token:
        auth_hdr = request.headers.get("Authorization", "").strip()
        if auth_hdr.lower().startswith("bearer "):
            token = auth_hdr[7:].strip()
            if token and hmac.compare_digest(token, webapp_token):
                admin_id = settings.admin_tg_ids[0] if settings.admin_tg_ids else (
                    settings.allowed_tg_ids[0] if settings.allowed_tg_ids else 0
                )
                return {
                    "id": int(admin_id),
                    "first_name": "Web",
                    "username": "",
                    "is_admin": True,
                    "via": "bearer",
                }
    return None
