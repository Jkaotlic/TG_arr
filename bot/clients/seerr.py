"""Seerr (Jellyseerr/Overseerr) async API client for discovery, details, requests, and TMDb images."""

import re
import time
from typing import Any, Optional

import aiohttp
import structlog

logger = structlog.get_logger()

ALLOWED_TMDB_SIZES = frozenset({"w185", "w342", "w500", "w780", "w1280"})
_TMDB_IMAGE_RE = re.compile(r"^/[A-Za-z0-9_.-]+\.(?:jpg|jpeg|png|webp)$", re.IGNORECASE)


class SeerrError(Exception):
    """Raised when a Seerr API call fails."""


class SeerrClient:
    """Async client for Seerr v1 API with optional TMDb image proxy support."""

    def __init__(
        self,
        base_url: str,
        api_key: str,
        *,
        timeout: float = 15.0,
        tmdb_proxy_url: Optional[str] = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.timeout = aiohttp.ClientTimeout(total=timeout)
        self.tmdb_proxy_url = (tmdb_proxy_url or "").strip() or None
        self._session: Optional[aiohttp.ClientSession] = None

    async def _get_session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(timeout=self.timeout)
        return self._session

    async def close(self) -> None:
        if self._session and not self._session.closed:
            await self._session.close()
        self._session = None

    async def _request(
        self,
        method: str,
        path: str,
        *,
        params: Optional[dict[str, Any]] = None,
        json_body: Optional[dict[str, Any]] = None,
    ) -> Any:
        session = await self._get_session()
        url = f"{self.base_url}{path}"
        headers = {"X-Api-Key": self.api_key, "Accept": "application/json"}
        try:
            async with session.request(method, url, params=params, json=json_body, headers=headers) as resp:
                text = await resp.text()
                if resp.status >= 400:
                    raise SeerrError(f"Seerr {method} {path} returned HTTP {resp.status}: {text[:200]}")
                if not text:
                    return {}
                return await resp.json(content_type=None)
        except SeerrError:
            raise
        except Exception as exc:
            raise SeerrError(f"Seerr {method} {path} failed: {exc}") from exc

    async def check_connection(self) -> tuple[bool, Optional[str], Optional[float]]:
        start = time.monotonic()
        try:
            data = await self._request("GET", "/api/v1/status")
            elapsed = round((time.monotonic() - start) * 1000, 2)
            return True, str(data.get("version") or "ok"), elapsed
        except Exception as exc:
            elapsed = round((time.monotonic() - start) * 1000, 2)
            logger.warning("seerr_health_failed", error=str(exc))
            return False, None, elapsed

    async def discover(self, kind: str = "trending", page: int = 1, language: str = "ru") -> dict[str, Any]:
        route_map = {
            "trending": "/api/v1/discover/trending",
            "movies": "/api/v1/discover/movies",
            "tv": "/api/v1/discover/tv",
        }
        path = route_map.get(kind, route_map["trending"])
        return await self._request("GET", path, params={"page": max(1, int(page)), "language": language})

    async def search(self, query: str, page: int = 1, language: str = "ru") -> dict[str, Any]:
        return await self._request(
            "GET",
            "/api/v1/search",
            params={"query": query, "page": max(1, int(page)), "language": language},
        )

    async def get_details(self, media_type: str, tmdb_id: int, language: str = "ru") -> dict[str, Any]:
        mt = "tv" if media_type in ("tv", "series", "anime") else "movie"
        return await self._request("GET", f"/api/v1/{mt}/{int(tmdb_id)}", params={"language": language})

    async def get_service_servers(self, service: str) -> list[dict[str, Any]]:
        svc = "sonarr" if service in ("sonarr", "tv", "series", "anime") else "radarr"
        data = await self._request("GET", f"/api/v1/service/{svc}")
        return data if isinstance(data, list) else []

    async def get_service_profiles(self, service: str) -> dict[str, Any]:
        svc = "sonarr" if service in ("sonarr", "tv", "series", "anime") else "radarr"
        servers = await self.get_service_servers(svc)
        if not servers:
            return {"server_id": None, "profiles": [], "root_folders": []}
        server = next((s for s in servers if s.get("isDefault")), servers[0])
        sid = server.get("id")
        detail = await self._request("GET", f"/api/v1/service/{svc}/{sid}")
        profiles = detail.get("profiles") or [] if isinstance(detail, dict) else []
        root_folders = detail.get("rootFolders") or [] if isinstance(detail, dict) else []
        return {
            "server_id": sid,
            "default_profile_id": server.get("activeProfileId"),
            "default_root_folder": server.get("activeDirectory"),
            "profiles": [
                {"id": p.get("id"), "name": p.get("name", "")}
                for p in profiles
                if isinstance(p, dict) and p.get("id") is not None
            ],
            "root_folders": [
                {"id": r.get("id"), "path": r.get("path", "")}
                for r in root_folders
                if isinstance(r, dict) and r.get("path")
            ],
        }

    async def create_request(
        self,
        media_type: str,
        tmdb_id: int,
        *,
        seasons: Optional[list[int]] = None,
        profile_id: Optional[int] = None,
        server_id: Optional[int] = None,
        root_folder: Optional[str] = None,
    ) -> dict[str, Any]:
        mt = "tv" if media_type in ("tv", "series", "anime") else "movie"
        payload: dict[str, Any] = {
            "mediaType": mt,
            "mediaId": int(tmdb_id),
        }
        if mt == "tv":
            payload["seasons"] = sorted({int(s) for s in seasons}) if seasons else "all"
        if profile_id is not None:
            payload["profileId"] = int(profile_id)
        if server_id is not None:
            payload["serverId"] = int(server_id)
        if root_folder:
            payload["rootFolder"] = str(root_folder)
        return await self._request("POST", "/api/v1/request", json_body=payload)

    async def list_requests(self, take: int = 25, skip: int = 0) -> dict[str, Any]:
        return await self._request(
            "GET",
            "/api/v1/request",
            params={"take": max(1, min(100, int(take))), "skip": max(0, int(skip)), "sort": "added"},
        )

    @staticmethod
    def validate_tmdb_image(size: str, image_path: str) -> bool:
        if size not in ALLOWED_TMDB_SIZES:
            return False
        if not image_path.startswith("/"):
            image_path = "/" + image_path
        return bool(_TMDB_IMAGE_RE.match(image_path)) and ".." not in image_path

    async def fetch_tmdb_image(self, size: str, filename: str) -> tuple[str, bytes]:
        image_path = filename if filename.startswith("/") else f"/{filename}"
        if not self.validate_tmdb_image(size, image_path):
            raise SeerrError("invalid image size or path")
        candidates = [
            f"{self.base_url}/imageproxy/tmdb/t/p/{size}{image_path}",
            f"https://image.tmdb.org/t/p/{size}{image_path}",
        ]
        session = await self._get_session()
        req_timeout = aiohttp.ClientTimeout(total=8)
        last_err: Optional[Exception] = None
        for url in candidates:
            try:
                async with session.get(url, timeout=req_timeout) as resp:
                    if resp.status != 200:
                        last_err = SeerrError(f"TMDb image HTTP {resp.status}")
                        continue
                    ctype = resp.headers.get("Content-Type", "image/jpeg").split(";", 1)[0].strip().lower()
                    if ctype == "image/jpg":
                        ctype = "image/jpeg"
                    data = await resp.read()
                    if len(data) > 4 * 1024 * 1024:
                        raise SeerrError("TMDb image exceeds limit")
                    return ctype or "image/jpeg", data
            except SeerrError:
                raise
            except Exception as exc:
                last_err = exc
        raise SeerrError(f"TMDb image fetch failed: {last_err}")
