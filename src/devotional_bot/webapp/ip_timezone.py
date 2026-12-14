"""Request-IP to canonical IANA timezone resolver (replaces GPS location sharing).

Resolution hierarchy:
1. Extract real client IP from X-Forwarded-For / X-Real-IP / socket peer IP.
2. Skip private/loopback/reserved IPs immediately (e.g. localhost dev testing).
3. Check in-memory TTL cache to avoid redundant lookups.
4. Tier 1 (offline): If `geoip_db_path` is configured and `geoip2` is installed,
   resolve locally in <1ms from a MaxMind GeoLite2-City / DB-IP .mmdb database.
5. Tier 2 (online fallback): Query configurable HTTPS IP geolocation endpoint
   (default: `https://ipwho.is/{ip}`) and validate the returned IANA timezone.
"""

from __future__ import annotations

import ipaddress
import logging
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

from devotional_bot.domain.timezones import format_utc_offset, is_valid_iana

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class IpTimezoneResult:
    client_ip: str | None
    time_zone: str | None
    utc_offset: str | None
    source: str  # "geoip_db" | "ip_api" | "cache" | "private_ip" | "unavailable"


def extract_client_ip(
    *,
    x_forwarded_for: str | None = None,
    x_real_ip: str | None = None,
    peer_host: str | None = None,
) -> str | None:
    """Extract the originating client IP address from reverse-proxy headers or socket peer."""
    candidates: list[str] = []
    if x_forwarded_for:
        # Leftmost IP in X-Forwarded-For is the original client
        candidates.extend(part.strip() for part in x_forwarded_for.split(",") if part.strip())
    if x_real_ip and x_real_ip.strip():
        candidates.append(x_real_ip.strip())
    if peer_host and peer_host.strip():
        candidates.append(peer_host.strip())

    for raw in candidates:
        try:
            return str(ipaddress.ip_address(raw))
        except ValueError:
            continue
    return None


def is_public_ip(ip_str: str) -> bool:
    try:
        ip = ipaddress.ip_address(ip_str)
    except ValueError:
        return False
    return ip.is_global and not (ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved)


class IpTimezoneResolver:
    def __init__(
        self,
        *,
        geoip_db_path: Path | None = None,
        api_url_template: str = "https://ipwho.is/{ip}",
        timeout_seconds: float = 2.5,
        cache_ttl_seconds: int = 3600,
        max_cache_entries: int = 1024,
    ) -> None:
        self._geoip_db_path = geoip_db_path
        self._api_url_template = api_url_template
        self._timeout_seconds = timeout_seconds
        self._cache_ttl_seconds = cache_ttl_seconds
        self._max_cache_entries = max_cache_entries
        self._cache: dict[str, tuple[float, str]] = {}
        self._geoip_reader: Any | None = None
        self._geoip_initialized = False

    def _get_geoip_reader(self) -> Any | None:
        if self._geoip_initialized:
            return self._geoip_reader
        self._geoip_initialized = True
        if self._geoip_db_path is None or not self._geoip_db_path.is_file():
            return None
        try:
            import geoip2.database

            self._geoip_reader = geoip2.database.Reader(str(self._geoip_db_path))
            logger.info("Loaded local GeoIP database: %s", self._geoip_db_path)
        except Exception as exc:
            logger.warning("Could not load GeoIP database at %s: %s", self._geoip_db_path, exc)
            self._geoip_reader = None
        return self._geoip_reader

    def _lookup_geoip_db(self, ip_str: str) -> str | None:
        reader = self._get_geoip_reader()
        if reader is None:
            return None
        try:
            resp = reader.city(ip_str)
            tz_name = getattr(resp.location, "time_zone", None)
            if isinstance(tz_name, str) and is_valid_iana(tz_name):
                return tz_name
        except Exception:
            return None
        return None

    async def _lookup_http_api(self, ip_str: str) -> str | None:
        if not self._api_url_template:
            return None
        url = self._api_url_template.format(ip=ip_str)
        try:
            async with httpx.AsyncClient(timeout=self._timeout_seconds) as client:
                response = await client.get(url)
                response.raise_for_status()
                payload = response.json()
        except Exception as exc:
            logger.debug("IP timezone API lookup failed for %s: %s", ip_str, exc)
            return None

        tz_name = _extract_timezone_from_payload(payload)
        if tz_name and is_valid_iana(tz_name):
            return tz_name
        return None

    def _cache_get(self, ip_str: str) -> str | None:
        entry = self._cache.get(ip_str)
        if entry is None:
            return None
        expires_at, tz_name = entry
        if time.monotonic() >= expires_at:
            self._cache.pop(ip_str, None)
            return None
        return tz_name

    def _cache_put(self, ip_str: str, tz_name: str) -> None:
        if len(self._cache) >= self._max_cache_entries:
            # Evict oldest entry
            oldest_key = next(iter(self._cache))
            self._cache.pop(oldest_key, None)
        self._cache[ip_str] = (time.monotonic() + self._cache_ttl_seconds, tz_name)

    async def resolve(
        self,
        *,
        x_forwarded_for: str | None = None,
        x_real_ip: str | None = None,
        peer_host: str | None = None,
    ) -> IpTimezoneResult:
        client_ip = extract_client_ip(
            x_forwarded_for=x_forwarded_for,
            x_real_ip=x_real_ip,
            peer_host=peer_host,
        )
        if not client_ip or not is_public_ip(client_ip):
            return IpTimezoneResult(
                client_ip=client_ip,
                time_zone=None,
                utc_offset=None,
                source="private_ip",
            )

        cached = self._cache_get(client_ip)
        if cached:
            return IpTimezoneResult(
                client_ip=client_ip,
                time_zone=cached,
                utc_offset=format_utc_offset(cached),
                source="cache",
            )

        from_db = self._lookup_geoip_db(client_ip)
        if from_db:
            self._cache_put(client_ip, from_db)
            return IpTimezoneResult(
                client_ip=client_ip,
                time_zone=from_db,
                utc_offset=format_utc_offset(from_db),
                source="geoip_db",
            )

        from_api = await self._lookup_http_api(client_ip)
        if from_api:
            self._cache_put(client_ip, from_api)
            return IpTimezoneResult(
                client_ip=client_ip,
                time_zone=from_api,
                utc_offset=format_utc_offset(from_api),
                source="ip_api",
            )

        return IpTimezoneResult(
            client_ip=client_ip,
            time_zone=None,
            utc_offset=None,
            source="unavailable",
        )


def _extract_timezone_from_payload(payload: Any) -> str | None:
    """Support common JSON response shapes (ipwho.is, ipapi.co, ip-api.com)."""
    if not isinstance(payload, dict):
        return None
    tz_field = payload.get("timezone")
    if isinstance(tz_field, str):
        return tz_field
    if isinstance(tz_field, dict):
        tz_id = tz_field.get("id")
        if isinstance(tz_id, str):
            return tz_id
    tz_alt = payload.get("time_zone")
    if isinstance(tz_alt, str):
        return tz_alt
    return None
