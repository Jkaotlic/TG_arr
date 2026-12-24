"""Tests for TG_arr Media Mini App auth, Seerr client, DB notifications, and API routes."""

import hashlib
import hmac
import json
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from urllib.parse import urlencode

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from bot.clients.seerr import SeerrClient
from bot.db import Database
from bot.models import ContentType, QualityInfo, SearchResult, TorrServerStats, TorrServerTorrent
from bot.webapp_api import _RELEASE_CACHE, register_webapp_routes
from bot.webapp_auth import verify_telegram_init_data


def _sign_init_data(user: dict, bot_token: str, auth_date: int | None = None) -> str:
    ts = int(time.time()) if auth_date is None else auth_date
    fields = {
        "auth_date": str(ts),
        "user": json.dumps(user, separators=(",", ":")),
    }
    check = "\n".join(f"{k}={fields[k]}" for k in sorted(fields))
    secret = hmac.new(b"WebAppData", bot_token.encode("utf-8"), hashlib.sha256).digest()
    sig = hmac.new(secret, check.encode("utf-8"), hashlib.sha256).hexdigest()
    fields["hash"] = sig
    return urlencode(fields)


def test_verify_telegram_init_data_valid_and_invalid():
    tok = "123456:TEST_TOKEN"
    good = _sign_init_data({"id": 42, "first_name": "Anex"}, tok)
    user = verify_telegram_init_data(good, tok)
    assert user is not None and user["id"] == 42

    assert verify_telegram_init_data(good, "wrong:token") is None
    expired = _sign_init_data({"id": 42}, tok, auth_date=int(time.time()) - 90000)
    assert verify_telegram_init_data(expired, tok, max_age_sec=86400) is None
    assert verify_telegram_init_data("bad=payload", tok) is None


def test_seerr_validate_tmdb_image_ssrf_guard():
    assert SeerrClient.validate_tmdb_image("w342", "/abc123.jpg") is True
    assert SeerrClient.validate_tmdb_image("w780", "poster_1.webp") is True
    assert SeerrClient.validate_tmdb_image("original", "/abc.jpg") is False
    assert SeerrClient.validate_tmdb_image("w342", "/../../etc/passwd") is False
    assert SeerrClient.validate_tmdb_image("w342", "https://evil.example/a.jpg") is False
    assert SeerrClient.validate_tmdb_image("w342", "/nested/path.jpg") is False


@pytest.mark.asyncio
async def test_webapp_api_end_to_end():
    _RELEASE_CACHE.clear()
    db = Database(":memory:")
    await db.connect()
    try:
        await db.add_notification("library", "Дюна — в библиотеке", "4K HDR", "")
        await db.add_notification("alert", "Prowlarr timeout", "indexer down", "")

        bot_token = "9999:UNIT_TEST_BOT"
        settings = SimpleNamespace(
            telegram_bot_token=bot_token,
            allowed_tg_ids=[1001],
            admin_tg_ids=[1001],
            webapp_token="web-bearer-secret",
            seerr_enabled=True,
            torrserver_enabled=True,
            qbittorrent_enabled=True,
            lidarr_enabled=False,
            slskd_enabled=False,
            emby_enabled=False,
            navidrome_enabled=False,
            slskd_search_timeout=10.0,
            emby_public_url="",
            emby_url="",
            is_user_allowed=lambda uid: uid == 1001,
            is_admin=lambda uid: uid == 1001,
        )

        mock_seerr = MagicMock()
        mock_seerr.validate_tmdb_image = SeerrClient.validate_tmdb_image
        mock_seerr.discover = AsyncMock(return_value={
            "page": 1,
            "totalPages": 3,
            "results": [{
                "id": 438631,
                "mediaType": "movie",
                "title": "Дюна",
                "releaseDate": "2021-09-15",
                "voteAverage": 8.2,
                "posterPath": "/dune.jpg",
                "backdropPath": "/dune_bg.jpg",
                "mediaInfo": {"status": 5},
            }],
        })
        mock_seerr.get_details = AsyncMock(return_value={
            "id": 438631,
            "title": "Дюна",
            "originalTitle": "Dune",
            "releaseDate": "2021-09-15",
            "voteAverage": 8.2,
            "posterPath": "/dune.jpg",
            "mediaInfo": {"status": 5, "externalServiceId": 7},
            "genres": [{"name": "Фантастика"}],
        })
        mock_seerr.get_service_profiles = AsyncMock(return_value={
            "server_id": 0,
            "default_profile_id": 6,
            "default_root_folder": "G:\\radarr\\Films",
            "profiles": [{"id": 6, "name": "4k/1080p"}],
            "root_folders": [],
        })
        mock_seerr.list_requests = AsyncMock(return_value={"results": []})
        mock_seerr.fetch_tmdb_image = AsyncMock(return_value=("image/jpeg", b"JPEGDATA"))

        sample_release = SearchResult(
            guid="g1",
            title="Dune.2021.2160p.WEB-DL.DV.HDR.Rus.MVO",
            indexer="RuTracker",
            size=18 * 1024**3,
            seeders=120,
            magnet_url="magnet:?xt=urn:btih:ABCDEF",
            quality=QualityInfo(resolution="2160p", hdr="DV HDR", voice="MVO"),
            origin="arr",
            indexer_id=1,
        )

        mock_ss = MagicMock()
        mock_ss.search_releases_for_title = AsyncMock(return_value=[sample_release])

        mock_ts_svc = MagicMock()
        mock_ts_svc.add_and_publish = AsyncMock(return_value=SimpleNamespace(
            torrent=TorrServerTorrent(hash="abc123", title="Дюна"),
            metadata_ready=True,
            stream_url="http://127.0.0.1:8090/stream/dune.mkv",
            sync=SimpleNamespace(status="ok"),
        ))

        mock_qbit = MagicMock()
        mock_qbit.get_transfer_info = AsyncMock(return_value={"dl_info_speed": 1024, "up_info_speed": 256})
        mock_qbit.get_speed_limits_mode = AsyncMock(return_value=0)
        mock_qbit.get_torrents = AsyncMock(return_value=[])

        mock_ts = MagicMock()
        mock_ts.get_stats = AsyncMock(return_value=TorrServerStats(version="128", cache_size=1024, total_size=2048))
        mock_ts.list_torrents = AsyncMock(return_value=[])

        logger = MagicMock()
        app = web.Application()
        register_webapp_routes(app, db, settings, logger)

        async with TestClient(TestServer(app)) as client:
            with (
                patch("bot.webapp_api.get_seerr", AsyncMock(return_value=mock_seerr)),
                patch("bot.webapp_api._build_search_service", AsyncMock(return_value=mock_ss)),
                patch("bot.webapp_api.get_torrserver_service", AsyncMock(return_value=mock_ts_svc)),
                patch("bot.webapp_api.get_qbittorrent", AsyncMock(return_value=mock_qbit)),
                patch("bot.webapp_api.get_torrserver", AsyncMock(return_value=mock_ts)),
                patch("bot.webapp_api.get_slskd", AsyncMock(return_value=None)),
                patch("bot.webapp_api.get_emby", AsyncMock(return_value=None)),
            ):
                # 1. Unauthenticated -> 401
                r = await client.get("/mediaapp/api/discover?kind=trending")
                assert r.status == 401

                # 2. Valid Telegram initData -> 200
                tg_hdr = {"X-Telegram-Init-Data": _sign_init_data({"id": 1001, "first_name": "Anex"}, bot_token)}
                r = await client.get("/mediaapp/api/discover?kind=trending", headers=tg_hdr)
                assert r.status == 200
                body = await r.json()
                assert body["items"][0]["poster_url"] == "/mediaapp/api/img/w342/dune.jpg"
                assert body["items"][0]["status"] == "available"

                # 3. Unknown user in valid signature -> 401
                stranger_hdr = {"X-Telegram-Init-Data": _sign_init_data({"id": 9999}, bot_token)}
                r = await client.get("/mediaapp/api/me", headers=stranger_hdr)
                assert r.status == 401

                # 4. Bearer fallback works
                bearer = {"Authorization": "Bearer web-bearer-secret"}
                r = await client.get("/mediaapp/api/me", headers=bearer)
                assert r.status == 200

                # 5. Image proxy validates SSRF and caches
                r = await client.get("/mediaapp/api/img/original/dune.jpg")
                assert r.status == 400
                r = await client.get("/mediaapp/api/img/w342/dune.jpg")
                assert r.status == 200
                assert await r.read() == b"JPEGDATA"

                # 6. Releases + TorrServer add via cached release token
                r = await client.get("/mediaapp/api/title/movie/438631/releases", headers=tg_hdr)
                assert r.status == 200
                rels = (await r.json())["releases"]
                assert len(rels) == 1
                assert rels[0]["seeders"] == 120
                tok = rels[0]["token"]

                r = await client.post(
                    "/mediaapp/api/torrserver/add",
                    headers=tg_hdr,
                    json={"release_token": tok, "title": "Дюна"},
                )
                assert r.status == 200
                ts_body = await r.json()
                assert ts_body["ok"] is True
                assert ts_body["stream_url"] == "http://127.0.0.1:8090/stream/dune.mkv"

                # 7. Downloads & notifications
                r = await client.get("/mediaapp/api/downloads", headers=tg_hdr)
                assert r.status == 200
                dl = await r.json()
                assert dl["qbittorrent"]["dl_speed"] == 1024

                r = await client.get("/mediaapp/api/notifications?kind=library", headers=tg_hdr)
                assert r.status == 200
                notifs = (await r.json())["items"]
                assert any("Дюна" in n["title"] for n in notifs)
                assert all(n["kind"] == "library" for n in notifs)
    finally:
        await db.close()
