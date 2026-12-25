"""HTTP API and static SPA routes for the TG_arr Media Mini App (/mediaapp/)."""

from __future__ import annotations

import asyncio
import html
import mimetypes
import re
import secrets
import time
from collections import OrderedDict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from aiohttp import web

from bot.clients.registry import (
    get_deezer,
    get_emby,
    get_lidarr,
    get_navidrome,
    get_prowlarr,
    get_qbittorrent,
    get_radarr,
    get_seerr,
    get_slskd,
    get_sonarr,
    get_torrserver,
    get_torrserver_service,
)
from bot.clients.seerr import SeerrError
from bot.clients.torrserver import TorrServerError
from bot.models import ActionLog, ActionType, ContentType, SearchResult, SlskdSearchResult
from bot.services.add_service import AddService
from bot.services.release_parser import enrich_from_title
from bot.services.scoring import ScoringService
from bot.services.search_service import SearchService
from bot.webapp_auth import authenticate_request

_WEBAPP_DIST = Path(__file__).parent / "webapp_dist"
_TAG_RE = re.compile(r"<[^>]+>")
_CACHE_TTL_SEC = 20 * 60
_MAX_CACHE_ITEMS = 600
_MAX_IMG_CACHE = 150

_RELEASE_CACHE: dict[str, tuple[float, SearchResult, ContentType, Optional[int]]] = {}
_SLSKD_CACHE: dict[str, tuple[float, SlskdSearchResult]] = {}
_ARTIST_CACHE: dict[str, tuple[float, Any]] = {}
_IMG_CACHE: OrderedDict[str, tuple[float, str, bytes]] = OrderedDict()


def _prune_cache(cache: dict[str, Any]) -> None:
    now = time.monotonic()
    expired = [k for k, v in cache.items() if now - v[0] > _CACHE_TTL_SEC]
    for k in expired:
        cache.pop(k, None)
    if len(cache) > _MAX_CACHE_ITEMS:
        oldest = sorted(cache.items(), key=lambda kv: kv[1][0])[: len(cache) - _MAX_CACHE_ITEMS]
        for k, _ in oldest:
            cache.pop(k, None)


def _strip_html(raw: str) -> str:
    return html.unescape(_TAG_RE.sub("", raw or "")).strip()


def _proxy_img_url(path: Optional[str], size: str = "w342") -> Optional[str]:
    if not path or not isinstance(path, str):
        return None
    clean = path.strip().lstrip("/")
    if not clean or "/" in clean or ".." in clean:
        return None
    return f"/mediaapp/api/img/{size}/{clean}"


def _status_from_media_info(info: Optional[dict[str, Any]]) -> str:
    if not isinstance(info, dict):
        return "none"
    code = info.get("status")
    # Seerr MediaStatus: 1=UNKNOWN, 2=PENDING, 3=PROCESSING, 4=PARTIALLY_AVAILABLE, 5=AVAILABLE
    return {
        5: "available",
        4: "partial",
        3: "processing",
        2: "pending",
    }.get(code, "none")


def _normalize_seerr_item(item: dict[str, Any], forced_type: Optional[str] = None) -> Optional[dict[str, Any]]:
    mt = forced_type or item.get("mediaType")
    if mt not in ("movie", "tv"):
        return None
    tmdb_id = item.get("id")
    if not isinstance(tmdb_id, int):
        return None
    title = item.get("title") or item.get("name") or item.get("originalTitle") or item.get("originalName") or ""
    date_str = item.get("releaseDate") or item.get("firstAirDate") or ""
    year = None
    if isinstance(date_str, str) and len(date_str) >= 4 and date_str[:4].isdigit():
        year = int(date_str[:4])
    rating = item.get("voteAverage")
    return {
        "tmdb_id": tmdb_id,
        "media_type": mt,
        "title": title,
        "original_title": item.get("originalTitle") or item.get("originalName") or "",
        "overview": item.get("overview") or "",
        "year": year,
        "rating": round(float(rating), 1) if isinstance(rating, (int, float)) and rating > 0 else None,
        "poster_url": _proxy_img_url(item.get("posterPath"), "w342"),
        "backdrop_url": _proxy_img_url(item.get("backdropPath"), "w780"),
        "status": _status_from_media_info(item.get("mediaInfo")),
    }


def _cache_release(rel: SearchResult, content_type: ContentType, arr_id: Optional[int]) -> str:
    _prune_cache(_RELEASE_CACHE)
    tok = secrets.token_urlsafe(9)
    _RELEASE_CACHE[tok] = (time.monotonic(), rel, content_type, arr_id)
    return tok


def _serialize_release(
    rel: SearchResult,
    content_type: ContentType,
    arr_id: Optional[int],
) -> dict[str, Any]:
    q = enrich_from_title(rel.quality, rel.title)
    tok = _cache_release(rel, content_type, arr_id)
    audio_tags = [x for x in (q.voice, q.audio) if x]
    sub_tags = [q.subtitle] if q.subtitle else []
    langs = [str(l) for l in (rel.languages or []) if l]
    for l in langs:
        if l not in audio_tags and l.lower() not in ("unknown", ""):
            audio_tags.append(l)
    return {
        "token": tok,
        "guid": rel.guid,
        "title": rel.title,
        "indexer": rel.indexer,
        "size_bytes": int(rel.size or 0),
        "seeders": rel.seeders,
        "leechers": rel.leechers,
        "resolution": q.resolution or "",
        "source": q.source or "",
        "codec": q.codec or "",
        "hdr": q.hdr or "",
        "audio_tags": audio_tags,
        "sub_tags": sub_tags,
        "score": int(rel.calculated_score or 0),
        "custom_format_score": int(rel.custom_format_score or 0),
        "rejected": bool(rel.rejected),
        "rejections": list(rel.rejections or [])[:3],
        "is_season_pack": bool(rel.is_season_pack),
        "protocol": rel.protocol or "torrent",
        "origin": rel.origin,
        "has_link": bool(rel.magnet_url or rel.download_url),
        "arr_id": arr_id,
    }


async def _build_search_service() -> SearchService:
    radarr = await get_radarr()
    sonarr = await get_sonarr()
    prowlarr = await get_prowlarr()
    lidarr = await get_lidarr()
    return SearchService(radarr=radarr, sonarr=sonarr, prowlarr=prowlarr, lidarr=lidarr)


async def _build_add_service() -> AddService:
    radarr = await get_radarr()
    sonarr = await get_sonarr()
    lidarr = await get_lidarr()
    qbit = await get_qbittorrent()
    return AddService(radarr=radarr, sonarr=sonarr, lidarr=lidarr, qbittorrent=qbit)


def register_webapp_routes(app: web.Application, db, settings, logger) -> None:
    """Attach /mediaapp/ SPA and /mediaapp/api/* endpoints to an aiohttp app."""

    @web.middleware
    async def webapp_log_middleware(request: web.Request, handler):
        if not request.path.startswith("/mediaapp") or request.path.startswith("/mediaapp/api/img/"):
            return await handler(request)
        t0 = time.monotonic()
        status = 500
        try:
            resp = await handler(request)
            status = resp.status
            return resp
        except web.HTTPException as exc:
            status = exc.status
            raise
        finally:
            logger.info(
                "webapp_request",
                method=request.method,
                path=request.path,
                status=status,
                ms=int((time.monotonic() - t0) * 1000),
                has_init=bool(request.headers.get("X-Telegram-Init-Data")),
                has_auth=bool(request.headers.get("Authorization")),
            )

    app.middlewares.append(webapp_log_middleware)

    async def require_auth(request: web.Request) -> tuple[Optional[dict[str, Any]], Optional[web.Response]]:
        user = await authenticate_request(request, settings, db)
        if user is None:
            return None, web.json_response({"ok": False, "error": "unauthorized"}, status=401)
        return user, None

    async def handle_me(request: web.Request) -> web.Response:
        user, err = await require_auth(request)
        if err:
            return err
        return web.json_response({
            "ok": True,
            "user": user,
            "capabilities": {
                "seerr": bool(getattr(settings, "seerr_enabled", False)),
                "torrserver": bool(settings.torrserver_enabled),
                "qbittorrent": bool(settings.qbittorrent_enabled),
                "music": bool(settings.lidarr_enabled or settings.slskd_enabled),
                "emby": bool(settings.emby_enabled),
                "navidrome": bool(settings.navidrome_enabled),
            },
        })

    async def handle_img(request: web.Request) -> web.Response:
        size = request.match_info.get("size", "")
        filename = request.match_info.get("filename", "")
        seerr = await get_seerr()
        if seerr is None:
            return web.Response(status=404, text="seerr unavailable")
        if not seerr.validate_tmdb_image(size, filename):
            return web.Response(status=400, text="invalid image path")
        key = f"{size}/{filename}"
        now = time.monotonic()
        cached = _IMG_CACHE.get(key)
        if cached and now - cached[0] < 86400:
            _IMG_CACHE.move_to_end(key)
            return web.Response(
                body=cached[2],
                content_type=cached[1],
                headers={"Cache-Control": "public, max-age=86400"},
            )
        try:
            ctype, data = await seerr.fetch_tmdb_image(size, filename)
        except SeerrError:
            return web.Response(status=404, text="image not found")
        _IMG_CACHE[key] = (now, ctype, data)
        _IMG_CACHE.move_to_end(key)
        while len(_IMG_CACHE) > _MAX_IMG_CACHE:
            _IMG_CACHE.popitem(last=False)
        return web.Response(
            body=data,
            content_type=ctype,
            headers={"Cache-Control": "public, max-age=86400"},
        )

    async def handle_discover(request: web.Request) -> web.Response:
        _, err = await require_auth(request)
        if err:
            return err
        kind = request.query.get("kind", "trending").strip().lower()
        try:
            page = max(1, int(request.query.get("page", "1")))
        except ValueError:
            page = 1

        if kind == "music":
            deezer = await get_deezer()
            if deezer is None:
                return web.json_response({"ok": True, "kind": kind, "page": 1, "total_pages": 1, "items": []})
            artists = await deezer.get_trending_artists(limit=20)
            return web.json_response({
                "ok": True,
                "kind": kind,
                "page": 1,
                "total_pages": 1,
                "items": [
                    {
                        "name": a.get("name", ""),
                        "deezer_id": a.get("deezer_id"),
                        "picture_url": a.get("picture_url"),
                        "fans": a.get("fans"),
                    }
                    for a in artists
                ],
            })

        seerr = await get_seerr()
        if seerr is None:
            return web.json_response({"ok": False, "error": "Seerr не настроен"}, status=503)
        try:
            raw = await seerr.discover(kind=kind, page=page, language="ru")
        except SeerrError as exc:
            logger.warning("webapp_discover_failed", kind=kind, error=str(exc))
            return web.json_response({"ok": False, "error": str(exc)}, status=502)
        forced = "movie" if kind == "movies" else ("tv" if kind == "tv" else None)
        items = []
        for entry in raw.get("results") or []:
            if isinstance(entry, dict):
                norm = _normalize_seerr_item(entry, forced_type=forced)
                if norm:
                    items.append(norm)
        return web.json_response({
            "ok": True,
            "kind": kind,
            "page": int(raw.get("page") or page),
            "total_pages": int(raw.get("totalPages") or 1),
            "items": items,
        })

    async def handle_search(request: web.Request) -> web.Response:
        _, err = await require_auth(request)
        if err:
            return err
        q = request.query.get("q", "").strip()
        scope = request.query.get("scope", "all").strip().lower()
        if len(q) < 2:
            return web.json_response({
                "ok": True,
                "query": q,
                "titles": [],
                "artists": [],
                "slskd": [],
                "releases": [],
            })

        titles: list[dict[str, Any]] = []
        artists: list[dict[str, Any]] = []
        slskd_items: list[dict[str, Any]] = []
        releases: list[dict[str, Any]] = []

        async def do_seerr() -> None:
            seerr = await get_seerr()
            if seerr is None:
                return
            try:
                raw = await seerr.search(q, page=1, language="ru")
            except SeerrError as exc:
                logger.warning("webapp_seerr_search_failed", query=q, error=str(exc))
                return
            for entry in raw.get("results") or []:
                if not isinstance(entry, dict):
                    continue
                norm = _normalize_seerr_item(entry)
                if not norm:
                    continue
                if scope in ("movie", "tv") and norm["media_type"] != scope:
                    continue
                titles.append(norm)

        async def do_music() -> None:
            lidarr, slskd, navidrome = await asyncio.gather(
                get_lidarr(), get_slskd(), get_navidrome(),
            )
            if lidarr is not None:
                try:
                    found = await lidarr.lookup_artist(q)
                    _prune_cache(_ARTIST_CACHE)
                    for art in (found or [])[:8]:
                        in_nav = False
                        if navidrome is not None:
                            try:
                                in_nav = bool(await navidrome.has_artist(art.name))
                            except Exception:
                                in_nav = False
                        tok = secrets.token_urlsafe(8)
                        _ARTIST_CACHE[tok] = (time.monotonic(), art)
                        artists.append({
                            "token": tok,
                            "name": art.name,
                            "foreign_artist_id": art.foreign_artist_id,
                            "lidarr_id": art.lidarr_id,
                            "in_navidrome": in_nav,
                            "poster_url": art.poster_url,
                        })
                except Exception as exc:
                    logger.warning("webapp_lidarr_search_failed", query=q, error=str(exc))

            if slskd is not None and scope == "music":
                try:
                    hits = await slskd.search(q, limit=12, timeout=min(12.0, settings.slskd_search_timeout))
                    _prune_cache(_SLSKD_CACHE)
                    for hit in hits or []:
                        tok = secrets.token_urlsafe(8)
                        _SLSKD_CACHE[tok] = (time.monotonic(), hit)
                        first = hit.files[0] if hit.files else None
                        folder_name = hit.folder.replace("\\", "/").rsplit("/", 1)[-1] if hit.folder else (first.name if first else "")
                        slskd_items.append({
                            "token": tok,
                            "username": hit.username,
                            "title": folder_name or q,
                            "track_count": hit.track_count,
                            "size_bytes": sum(f.size for f in hit.files),
                            "extension": (first.extension if first else "").upper(),
                            "bitrate": first.bitrate if first else None,
                            "has_free_slot": bool(hit.has_free_slot),
                            "queue_length": int(hit.queue_length or 0),
                        })
                except Exception as exc:
                    logger.warning("webapp_slskd_search_failed", query=q, error=str(exc))

        async def do_free() -> None:
            ss = await _build_search_service()
            try:
                raw_rels = await ss.search_free_text(q)
            except Exception as exc:
                logger.warning("webapp_free_search_failed", query=q, error=str(exc))
                return
            scorer = ScoringService()
            scored = scorer.sort_results(raw_rels or [])
            for rel in scored[:30]:
                ct = rel.detected_type if rel.detected_type != ContentType.UNKNOWN else ContentType.MOVIE
                releases.append(_serialize_release(rel, ct, None))

        tasks = []
        if scope in ("all", "movie", "tv"):
            tasks.append(do_seerr())
        if scope in ("all", "music"):
            tasks.append(do_music())
        if scope == "free":
            tasks.append(do_free())
        if tasks:
            await asyncio.gather(*tasks)

        return web.json_response({
            "ok": True,
            "query": q,
            "titles": titles[:20],
            "artists": artists,
            "slskd": slskd_items,
            "releases": releases,
        })

    async def handle_title_details(request: web.Request) -> web.Response:
        _, err = await require_auth(request)
        if err:
            return err
        media_type = "tv" if request.match_info.get("media_type") in ("tv", "series", "anime") else "movie"
        try:
            tmdb_id = int(request.match_info.get("tmdb_id", "0"))
        except ValueError:
            return web.json_response({"ok": False, "error": "invalid tmdb_id"}, status=400)

        seerr = await get_seerr()
        if seerr is None:
            return web.json_response({"ok": False, "error": "Seerr не настроен"}, status=503)
        try:
            detail = await seerr.get_details(media_type, tmdb_id, language="ru")
        except SeerrError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=502)

        svc = "sonarr" if media_type == "tv" else "radarr"
        profiles_info, emby = await asyncio.gather(
            seerr.get_service_profiles(svc),
            get_emby(),
            return_exceptions=True,
        )
        if isinstance(profiles_info, Exception):
            profiles_info = {"server_id": None, "profiles": [], "root_folders": []}
        if isinstance(emby, Exception):
            emby = None

        title = detail.get("title") or detail.get("name") or ""
        date_str = detail.get("releaseDate") or detail.get("firstAirDate") or ""
        year = int(date_str[:4]) if isinstance(date_str, str) and len(date_str) >= 4 and date_str[:4].isdigit() else None
        media_info = detail.get("mediaInfo") or {}
        arr_id = media_info.get("externalServiceId") if isinstance(media_info, dict) else None

        emby_url = None
        if emby is not None and isinstance(media_info, dict):
            emby_item_id = media_info.get("ratingKey") or media_info.get("jellyfinMediaId")
            pub_base = (settings.emby_public_url or settings.emby_url or "").rstrip("/")
            if emby_item_id and pub_base:
                try:
                    emby_url = await emby.watch_url(str(emby_item_id), public_base=pub_base)
                except Exception:
                    emby_url = None

        seasons = []
        if media_type == "tv":
            for s in detail.get("seasons") or []:
                if not isinstance(s, dict):
                    continue
                snum = s.get("seasonNumber")
                if not isinstance(snum, int) or snum <= 0:
                    continue
                seasons.append({
                    "season_number": snum,
                    "name": s.get("name") or f"Сезон {snum}",
                    "episode_count": int(s.get("episodeCount") or 0),
                    "air_date": s.get("airDate") or "",
                })

        rating = detail.get("voteAverage")
        genres = [g.get("name") for g in (detail.get("genres") or []) if isinstance(g, dict) and g.get("name")]
        return web.json_response({
            "ok": True,
            "tmdb_id": tmdb_id,
            "media_type": media_type,
            "title": title,
            "original_title": detail.get("originalTitle") or detail.get("originalName") or "",
            "overview": detail.get("overview") or "",
            "year": year,
            "runtime": detail.get("runtime"),
            "rating": round(float(rating), 1) if isinstance(rating, (int, float)) and rating > 0 else None,
            "genres": genres[:5],
            "poster_url": _proxy_img_url(detail.get("posterPath"), "w500"),
            "backdrop_url": _proxy_img_url(detail.get("backdropPath"), "w780"),
            "status": _status_from_media_info(media_info),
            "arr_id": arr_id,
            "emby_url": emby_url,
            "seasons": seasons,
            "profiles": profiles_info.get("profiles") or [],
            "default_profile_id": profiles_info.get("default_profile_id"),
            "server_id": profiles_info.get("server_id"),
            "default_root_folder": profiles_info.get("default_root_folder"),
        })

    async def handle_title_releases(request: web.Request) -> web.Response:
        _, err = await require_auth(request)
        if err:
            return err
        media_type = "tv" if request.match_info.get("media_type") in ("tv", "series", "anime") else "movie"
        try:
            tmdb_id = int(request.match_info.get("tmdb_id", "0"))
        except ValueError:
            return web.json_response({"ok": False, "error": "invalid tmdb_id"}, status=400)
        season_raw = request.query.get("season", "").strip()
        season = int(season_raw) if season_raw.isdigit() else None

        seerr = await get_seerr()
        if seerr is None:
            return web.json_response({"ok": False, "error": "Seerr не настроен"}, status=503)
        try:
            detail = await seerr.get_details(media_type, tmdb_id, language="ru")
        except SeerrError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=502)

        media_info = detail.get("mediaInfo") or {}
        arr_id = media_info.get("externalServiceId") if isinstance(media_info, dict) else None
        ct = ContentType.SERIES if media_type == "tv" else ContentType.MOVIE
        ss = await _build_search_service()

        rels: list[SearchResult] = []
        used_arr = False
        if isinstance(arr_id, int) and arr_id > 0:
            try:
                rels = await ss.search_releases_for_title(ct, arr_id, season=season)
                used_arr = bool(rels)
            except Exception as exc:
                logger.warning("webapp_arr_releases_failed", tmdb_id=tmdb_id, arr_id=arr_id, error=str(exc))

        if not rels:
            title = detail.get("originalTitle") or detail.get("originalName") or detail.get("title") or detail.get("name") or ""
            date_str = detail.get("releaseDate") or detail.get("firstAirDate") or ""
            year = date_str[:4] if isinstance(date_str, str) and len(date_str) >= 4 and date_str[:4].isdigit() else ""
            query = f"{title} {year}".strip() if (media_type == "movie" and year) else title
            if media_type == "tv" and season:
                query = f"{title} S{season:02d}".strip()
            try:
                rels = await ss.search_free_text(query, content_type=ct)
            except Exception as exc:
                logger.warning("webapp_fallback_releases_failed", query=query, error=str(exc))
                return web.json_response({"ok": False, "error": f"Поиск раздач не удался: {exc}"}, status=502)

        scorer = ScoringService()
        sorted_rels = scorer.sort_results(rels or [])
        out = [
            _serialize_release(r, ct, arr_id if used_arr else None)
            for r in sorted_rels[:40]
        ]
        return web.json_response({
            "ok": True,
            "source": "arr" if used_arr else "prowlarr",
            "arr_id": arr_id if used_arr else None,
            "releases": out,
        })

    async def handle_request(request: web.Request) -> web.Response:
        user, err = await require_auth(request)
        if err:
            return err
        try:
            body = await request.json()
        except Exception:
            return web.json_response({"ok": False, "error": "invalid json"}, status=400)
        media_type = "tv" if body.get("media_type") in ("tv", "series", "anime") else "movie"
        try:
            tmdb_id = int(body["tmdb_id"])
        except (KeyError, TypeError, ValueError):
            return web.json_response({"ok": False, "error": "invalid tmdb_id"}, status=400)
        seasons = body.get("seasons")
        if isinstance(seasons, list):
            seasons = [int(s) for s in seasons if isinstance(s, int) or (isinstance(s, str) and s.isdigit())]
        else:
            seasons = None
        profile_id = int(body["profile_id"]) if body.get("profile_id") else None

        seerr = await get_seerr()
        if seerr is None:
            return web.json_response({"ok": False, "error": "Seerr не настроен"}, status=503)
        try:
            svc_info = await seerr.get_service_profiles("sonarr" if media_type == "tv" else "radarr")
            res = await seerr.create_request(
                media_type,
                tmdb_id,
                seasons=seasons,
                profile_id=profile_id or svc_info.get("default_profile_id"),
                server_id=svc_info.get("server_id"),
                root_folder=svc_info.get("default_root_folder"),
            )
        except SeerrError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=502)

        title = str(body.get("title") or f"TMDb #{tmdb_id}")
        try:
            await db.add_notification("seerr", f"Запрошено: {title}", f"{media_type.upper()} через Seerr", "")
            await db.log_action(ActionLog(
                user_id=user["id"],
                action_type=ActionType.ADD,
                content_type=ContentType.SERIES if media_type == "tv" else ContentType.MOVIE,
                content_title=title,
                content_id=str(tmdb_id),
                success=True,
            ))
        except Exception:
            pass
        return web.json_response({"ok": True, "request_id": res.get("id"), "status": res.get("status")})

    async def handle_grab(request: web.Request) -> web.Response:
        user, err = await require_auth(request)
        if err:
            return err
        try:
            body = await request.json()
        except Exception:
            return web.json_response({"ok": False, "error": "invalid json"}, status=400)
        tok = str(body.get("release_token") or "").strip()
        cached = _RELEASE_CACHE.get(tok)
        if not cached:
            return web.json_response({"ok": False, "error": "Раздача устарела — обновите поиск"}, status=404)
        _, release, ct, arr_id = cached
        add_svc = await _build_add_service()
        try:
            ok, action_log = await add_svc.grab_release(release, ct, arr_id=arr_id, force_download=True)
        except Exception as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=502)
        if ok:
            try:
                await db.add_notification("download", f"Загрузка: {release.title[:100]}", release.indexer or "", "")
                action_log.user_id = user["id"]
                await db.log_action(action_log)
            except Exception:
                pass
        return web.json_response({
            "ok": bool(ok),
            "message": "Отправлено на скачивание" if ok else (action_log.error_message or "Не удалось поставить на скачивание"),
        })

    async def handle_torrserver_add(request: web.Request) -> web.Response:
        _, err = await require_auth(request)
        if err:
            return err
        try:
            body = await request.json()
        except Exception:
            return web.json_response({"ok": False, "error": "invalid json"}, status=400)
        tok = str(body.get("release_token") or "").strip()
        cached = _RELEASE_CACHE.get(tok)
        if not cached:
            return web.json_response({"ok": False, "error": "Раздача устарела — обновите поиск"}, status=404)
        _, release, _, _ = cached
        link = release.magnet_url or release.download_url or ""
        if not link:
            return web.json_response({"ok": False, "error": "У раздачи нет ссылки"}, status=400)
        ts_svc = await get_torrserver_service()
        if ts_svc is None:
            return web.json_response({"ok": False, "error": "TorrServer не настроен"}, status=503)
        title = str(body.get("title") or release.title).strip()[:160]
        poster = str(body.get("poster") or "").strip()
        try:
            result = await ts_svc.add_and_publish(link, title, poster=poster)
        except TorrServerError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=502)
        try:
            await db.add_notification("download", f"TorrServer: {title}", "Готово к просмотру", "")
        except Exception:
            pass
        return web.json_response({
            "ok": True,
            "hash": result.torrent.hash,
            "title": result.torrent.title,
            "metadata_ready": bool(result.metadata_ready),
            "stream_url": result.stream_url,
            "emby_synced": bool(result.sync and result.sync.status in ("ok", "already_running")),
        })

    async def handle_music_add(request: web.Request) -> web.Response:
        _, err = await require_auth(request)
        if err:
            return err
        try:
            body = await request.json()
        except Exception:
            return web.json_response({"ok": False, "error": "invalid json"}, status=400)
        kind = body.get("kind", "")
        tok = str(body.get("token") or "").strip()
        if kind == "artist":
            cached = _ARTIST_CACHE.get(tok)
            if not cached:
                return web.json_response({"ok": False, "error": "Исполнитель устарел — повторите поиск"}, status=404)
            _, artist = cached
            add_svc = await _build_add_service()
            try:
                profiles = await add_svc.get_lidarr_profiles()
                meta_profiles = await add_svc.get_lidarr_metadata_profiles()
                folders = await add_svc.get_lidarr_root_folders()
                if not profiles or not meta_profiles or not folders:
                    return web.json_response({"ok": False, "error": "Профили Lidarr не настроены"}, status=503)
                added, log = await add_svc.add_artist(
                    artist,
                    profiles[0]["id"],
                    meta_profiles[0]["id"],
                    folders[0]["path"],
                    search_for_missing=True,
                )
            except Exception as exc:
                return web.json_response({"ok": False, "error": str(exc)}, status=502)
            if added:
                try:
                    await db.add_notification("music", f"Музыка: {artist.name}", "Добавлено в Lidarr", "")
                except Exception:
                    pass
            return web.json_response({"ok": bool(added), "message": f"{artist.name} добавлен в Lidarr" if added else (log.error_message or "Ошибка")})

        if kind == "slskd":
            cached = _SLSKD_CACHE.get(tok)
            if not cached:
                return web.json_response({"ok": False, "error": "Раздача устарела — повторите поиск"}, status=404)
            _, hit = cached
            slskd = await get_slskd()
            if slskd is None:
                return web.json_response({"ok": False, "error": "slskd не настроен"}, status=503)
            try:
                await slskd.enqueue(hit.username, hit.files)
            except Exception as exc:
                return web.json_response({"ok": False, "error": str(exc)}, status=502)
            try:
                await db.add_notification("music", f"slskd: {hit.folder or hit.username}", f"Треков: {hit.track_count}", "")
            except Exception:
                pass
            return web.json_response({"ok": True, "message": f"Поставлено в очередь ({hit.track_count} тр.)"})

        return web.json_response({"ok": False, "error": "invalid kind"}, status=400)

    async def handle_downloads(request: web.Request) -> web.Response:
        _, err = await require_auth(request)
        if err:
            return err
        qbit, ts, slskd = await asyncio.gather(get_qbittorrent(), get_torrserver(), get_slskd())

        qb_data: dict[str, Any] = {"enabled": qbit is not None, "dl_speed": 0, "up_speed": 0, "alt_speed": False, "torrents": []}
        ts_data: dict[str, Any] = {"enabled": ts is not None, "cache_size": 0, "total_size": 0, "torrents": []}
        sk_data: dict[str, Any] = {"enabled": slskd is not None, "transfers": []}

        async def fetch_qb() -> None:
            if qbit is None:
                return
            try:
                info, mode, torrents = await asyncio.gather(
                    qbit.get_transfer_info(),
                    qbit.get_speed_limits_mode(),
                    qbit.get_torrents(sort="added_on", reverse=True, limit=40),
                )
                qb_data["dl_speed"] = int(info.get("dl_info_speed", 0) or 0)
                qb_data["up_speed"] = int(info.get("up_info_speed", 0) or 0)
                qb_data["alt_speed"] = bool(mode)
                qb_data["torrents"] = [
                    {
                        "hash": t.hash,
                        "name": t.name,
                        "size": int(t.size or 0),
                        "progress": round(float(t.progress or 0.0), 4),
                        "download_speed": int(t.download_speed or 0),
                        "upload_speed": int(t.upload_speed or 0),
                        "eta": t.eta,
                        "state": t.state.value if hasattr(t.state, "value") else str(t.state),
                        "category": t.category or "",
                        "seeds": int(t.seeds or 0),
                        "peers": int(t.peers or 0),
                    }
                    for t in torrents
                ]
            except Exception as exc:
                qb_data["error"] = str(exc)

        async def fetch_ts() -> None:
            if ts is None:
                return
            try:
                stats, torrents = await asyncio.gather(ts.get_stats(), ts.list_torrents())
                ts_data["cache_size"] = int(stats.cache_size or 0)
                ts_data["total_size"] = int(stats.total_size or 0)
                ts_data["version"] = stats.version
                out = []
                for t in torrents:
                    stream_url = None
                    videos = t.video_files
                    if videos:
                        stream_url = ts.stream_url(t.hash, videos[0].id, videos[0].path)
                    out.append({
                        "hash": t.hash,
                        "title": t.title,
                        "size": int(t.size or 0),
                        "stat_string": t.stat_string or "",
                        "stream_url": stream_url,
                    })
                ts_data["torrents"] = out
            except Exception as exc:
                ts_data["error"] = str(exc)

        async def fetch_sk() -> None:
            if slskd is None:
                return
            try:
                transfers = await slskd.get_transfers(include_completed=False)
                sk_data["transfers"] = [
                    {
                        "id": tr.id,
                        "username": tr.username,
                        "filename": tr.filename,
                        "state": tr.state,
                        "size": int(tr.size or 0),
                        "transferred": int(tr.transferred or 0),
                        "average_speed": float(tr.average_speed or 0.0),
                    }
                    for tr in (transfers or [])[:30]
                ]
            except Exception as exc:
                sk_data["error"] = str(exc)

        await asyncio.gather(fetch_qb(), fetch_ts(), fetch_sk())
        return web.json_response({"ok": True, "qbittorrent": qb_data, "torrserver": ts_data, "slskd": sk_data})

    async def handle_downloads_action(request: web.Request) -> web.Response:
        _, err = await require_auth(request)
        if err:
            return err
        try:
            body = await request.json()
        except Exception:
            return web.json_response({"ok": False, "error": "invalid json"}, status=400)
        action = str(body.get("action") or "").strip().lower()
        h = str(body.get("hash") or "").strip()
        try:
            if action == "toggle_alt_speed":
                qbit = await get_qbittorrent()
                if qbit is None:
                    return web.json_response({"ok": False, "error": "qBittorrent не настроен"}, status=503)
                await qbit.toggle_speed_limits_mode()
                return web.json_response({"ok": True})
            if action in ("pause", "resume", "delete", "delete_files"):
                if not h:
                    return web.json_response({"ok": False, "error": "missing hash"}, status=400)
                qbit = await get_qbittorrent()
                if qbit is None:
                    return web.json_response({"ok": False, "error": "qBittorrent не настроен"}, status=503)
                if action == "pause":
                    await qbit.pause([h])
                elif action == "resume":
                    await qbit.resume([h])
                elif action == "delete":
                    await qbit.delete([h], delete_files=False)
                else:
                    await qbit.delete([h], delete_files=True)
                return web.json_response({"ok": True})
            if action == "torrserver_delete":
                if not h:
                    return web.json_response({"ok": False, "error": "missing hash"}, status=400)
                ts = await get_torrserver()
                if ts is None:
                    return web.json_response({"ok": False, "error": "TorrServer не настроен"}, status=503)
                await ts.remove_torrent(h)
                return web.json_response({"ok": True})
        except Exception as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=502)
        return web.json_response({"ok": False, "error": "unknown action"}, status=400)

    async def handle_notifications(request: web.Request) -> web.Response:
        _, err = await require_auth(request)
        if err:
            return err
        try:
            limit = max(1, min(100, int(request.query.get("limit", "50"))))
        except ValueError:
            limit = 50
        kind = request.query.get("kind", "all").strip().lower()

        items: list[dict[str, Any]] = []
        try:
            rows = await db.list_notifications(limit=limit, kind="" if kind == "all" else kind)
            for r in rows:
                items.append({
                    "id": f"n-{r['id']}",
                    "kind": r["kind"],
                    "title": r["title"],
                    "detail": r["body"],
                    "url": r.get("url") or "",
                    "created_at": r["created_at"],
                })
        except Exception as exc:
            logger.warning("webapp_notif_log_failed", error=str(exc))

        if kind in ("all", "download", "library", "music"):
            try:
                actions = await db.get_all_actions(limit=30)
                for a in actions:
                    ct = a.content_type.value if hasattr(a.content_type, "value") else str(a.content_type)
                    k = "music" if ct == "music" else "download"
                    if kind != "all" and kind != k:
                        continue
                    title = a.content_title or a.release_title or a.query or a.action_type.value
                    items.append({
                        "id": f"a-{a.id}",
                        "kind": k,
                        "title": f"{a.action_type.value.upper()}: {title}",
                        "detail": a.release_title or a.error_message or "",
                        "url": "",
                        "created_at": a.created_at.isoformat() if isinstance(a.created_at, datetime) else str(a.created_at),
                    })
            except Exception as exc:
                logger.warning("webapp_actions_failed", error=str(exc))

        if kind in ("all", "seerr"):
            seerr = await get_seerr()
            if seerr is not None:
                try:
                    raw = await seerr.list_requests(take=20, skip=0)
                    for req_item in raw.get("results") or []:
                        if not isinstance(req_item, dict):
                            continue
                        media = req_item.get("media") or {}
                        mt = media.get("mediaType") or "movie"
                        tmdb_id = media.get("tmdbId")
                        created = req_item.get("createdAt") or datetime.now(timezone.utc).isoformat()
                        status_map = {1: "Ожидает", 2: "Одобрен", 3: "Отклонён", 4: "Частично", 5: "Доступно"}
                        st_label = status_map.get(req_item.get("status"), "Запрос")
                        items.append({
                            "id": f"s-{req_item.get('id')}",
                            "kind": "seerr",
                            "title": f"Seerr #{req_item.get('id')} ({mt} {tmdb_id})",
                            "detail": st_label,
                            "url": "",
                            "created_at": created,
                        })
                except Exception as exc:
                    logger.warning("webapp_seerr_requests_failed", error=str(exc))

        items.sort(key=lambda x: str(x.get("created_at") or ""), reverse=True)
        return web.json_response({"ok": True, "items": items[:limit]})

    async def handle_spa(request: web.Request) -> web.Response:
        if request.path == "/mediaapp":
            raise web.HTTPFound("/mediaapp/")
        tail = request.match_info.get("tail", "").lstrip("/")
        if not _WEBAPP_DIST.is_dir():
            return web.Response(status=503, text="Media Mini App frontend is not built yet")
        candidate = (_WEBAPP_DIST / tail).resolve() if tail else (_WEBAPP_DIST / "index.html").resolve()
        dist_root = _WEBAPP_DIST.resolve()
        if not str(candidate).startswith(str(dist_root)) or not candidate.is_file():
            candidate = dist_root / "index.html"
        ctype, _ = mimetypes.guess_type(str(candidate))
        headers = {}
        if tail.startswith("assets/"):
            headers["Cache-Control"] = "public, max-age=31536000, immutable"
        return web.Response(
            body=candidate.read_bytes(),
            content_type=ctype or "text/html",
            charset="utf-8" if (ctype or "text/html").startswith(("text/", "application/javascript", "application/json")) else None,
            headers=headers,
        )

    app.router.add_get("/mediaapp/api/me", handle_me)
    app.router.add_get("/mediaapp/api/img/{size}/{filename}", handle_img)
    app.router.add_get("/mediaapp/api/discover", handle_discover)
    app.router.add_get("/mediaapp/api/search", handle_search)
    app.router.add_get("/mediaapp/api/title/{media_type}/{tmdb_id}", handle_title_details)
    app.router.add_get("/mediaapp/api/title/{media_type}/{tmdb_id}/releases", handle_title_releases)
    app.router.add_post("/mediaapp/api/request", handle_request)
    app.router.add_post("/mediaapp/api/grab", handle_grab)
    app.router.add_post("/mediaapp/api/torrserver/add", handle_torrserver_add)
    app.router.add_post("/mediaapp/api/music/add", handle_music_add)
    app.router.add_get("/mediaapp/api/downloads", handle_downloads)
    app.router.add_post("/mediaapp/api/downloads/action", handle_downloads_action)
    app.router.add_get("/mediaapp/api/notifications", handle_notifications)
    app.router.add_get("/mediaapp", handle_spa)
    app.router.add_get("/mediaapp/", handle_spa)
    app.router.add_get("/mediaapp/{tail:.*}", handle_spa)
