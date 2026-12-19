"""HTTP client for the key-free SL open APIs.

* Transport: ``https://transport.integration.sl.se/v1``
* Deviations: ``https://deviations.integration.sl.se/v1``
* Journey Planner v2: ``https://journeyplanner.integration.sl.se/v2``

The old nearby-stops API was shut down on 30 June 2025, and ``/sites`` has no
radius search. Nearby lookups use site coordinates from ``/sites?expand=true``.
Mode filtering needs stop-area types, which only ``/stop-points`` carries.
"""

import asyncio
import logging
import time
from urllib.parse import urlparse

import httpx

from stockholm_public_transport_mcp import __version__
from stockholm_public_transport_mcp.errors import SLAPIError
from stockholm_public_transport_mcp.models import SiteRecord
from stockholm_public_transport_mcp.places import AREA_TYPE_TO_MODE, norm_name

logger = logging.getLogger(__name__)

TRANSPORT_BASE = "https://transport.integration.sl.se/v1"
DEVIATIONS_BASE = "https://deviations.integration.sl.se/v1"
JOURNEY_BASE = "https://journeyplanner.integration.sl.se/v2"
SL_AUTHORITY_ID = 1

USER_AGENT = (
    f"stockholm-public-transport-mcp/{__version__} (+https://github.com/Leopaexd/stockholm-public-transport-mcp)"
)
HEADERS = {"Accept": "application/json", "User-Agent": USER_AGENT}

# Catalogs change rarely. Live boards and journeys are not cached.
CATALOG_TTL_SECONDS = 6 * 60 * 60
# SL asks callers not to poll deviations more than about once a minute.
DEVIATION_TTL_SECONDS = 45
RETRY_STATUSES = {429, 500, 502, 503, 504}
MAX_CONCURRENT_REQUESTS = 8


def _aliases(value: object) -> list[str]:
    if isinstance(value, str) and value.strip():
        return [value.strip()]
    if isinstance(value, list):
        return [str(item).strip() for item in value if str(item).strip()]
    return []


def _area_ids(value: object) -> list[int]:
    if not isinstance(value, list):
        return []
    ids: list[int] = []
    for item in value:
        if isinstance(item, int) and not isinstance(item, bool):
            ids.append(item)
        elif isinstance(item, dict) and isinstance(item.get("id"), int):
            ids.append(item["id"])
        elif isinstance(item, str) and item.isdigit():
            ids.append(int(item))
    return ids


def parse_site(raw: object) -> SiteRecord | None:
    if not isinstance(raw, dict):
        return None
    try:
        site_id = int(raw["id"])
        gid = int(raw["gid"])
        name = str(raw["name"])
    except (KeyError, TypeError, ValueError):
        return None
    lat = raw.get("lat")
    lon = raw.get("lon")
    try:
        latitude = float(lat) if lat is not None else None
        longitude = float(lon) if lon is not None else None
    except (TypeError, ValueError):
        latitude = None
        longitude = None
    abbreviation = raw.get("abbreviation")
    note = raw.get("note")
    return SiteRecord(
        id=site_id,
        gid=gid,
        name=name,
        lat=latitude,
        lon=longitude,
        abbreviation=str(abbreviation) if abbreviation else None,
        aliases=_aliases(raw.get("alias")),
        note=str(note) if note else None,
        stop_area_ids=_area_ids(raw.get("stop_areas")),
    )


def _error_detail(response: httpx.Response) -> str:
    try:
        body = response.json()
    except ValueError:
        body = None
    if isinstance(body, dict):
        for key in ("message", "error", "detail", "title"):
            value = body.get(key)
            if isinstance(value, str) and value.strip():
                return " ".join(value.split())[:300]
    text = " ".join(response.text.split())
    if len(text) > 300:
        return text[:299] + "…"
    return text


class SLClient:
    """Async SL API client with a small in-process cache for static catalogs."""

    def __init__(
        self,
        http: httpx.AsyncClient | None = None,
        *,
        retry_delay: float = 1.0,
    ) -> None:
        self._http = http or httpx.AsyncClient(
            timeout=httpx.Timeout(30.0, connect=10.0),
            follow_redirects=True,
        )
        self._owns_http = http is None
        self._retry_delay = retry_delay
        self._semaphore = asyncio.Semaphore(MAX_CONCURRENT_REQUESTS)
        self._sites: list[SiteRecord] | None = None
        self._sites_at = 0.0
        self._area_modes: dict[int, set[str]] | None = None
        self._area_at = 0.0
        self._lines: list[dict[str, object]] | None = None
        self._lines_at = 0.0
        self._deviations: dict[tuple[object, ...], tuple[float, list[dict]]] = {}
        self._sites_lock = asyncio.Lock()
        self._area_lock = asyncio.Lock()
        self._lines_lock = asyncio.Lock()
        self._deviation_lock = asyncio.Lock()

    async def aclose(self) -> None:
        if self._owns_http:
            await self._http.aclose()

    async def _sleep_retry(self, response: httpx.Response) -> None:
        delay = self._retry_delay
        retry_after = response.headers.get("Retry-After")
        if retry_after:
            try:
                delay = min(float(retry_after), 3.0)
            except ValueError:
                delay = self._retry_delay
        if delay > 0:
            await asyncio.sleep(delay)

    async def _get(self, url: str, params: list[tuple[str, str]] | None = None) -> object:
        path = urlparse(url).path
        for attempt in range(2):
            try:
                async with self._semaphore:
                    response = await self._http.get(url, params=params, headers=HEADERS)
            except httpx.TimeoutException as exc:
                raise SLAPIError(f"SL API timed out calling {path}.") from exc
            except httpx.HTTPError as exc:
                raise SLAPIError(f"Could not reach the SL API ({exc.__class__.__name__}).") from exc
            if response.status_code in RETRY_STATUSES and attempt == 0:
                logger.warning("SL API HTTP %s for %s; retrying once", response.status_code, path)
                await self._sleep_retry(response)
                continue
            if response.status_code >= 400:
                detail = _error_detail(response)
                message = f"SL API returned HTTP {response.status_code} for {path}."
                if detail:
                    message = f"{message} {detail}"
                raise SLAPIError(message, status_code=response.status_code)
            try:
                return response.json()
            except ValueError as exc:
                raise SLAPIError(f"SL API returned non-JSON for {path}.") from exc
        raise SLAPIError(f"SL API request failed for {path}.")

    async def stop_finder(self, name: str) -> dict:
        payload = await self._get(
            f"{JOURNEY_BASE}/stop-finder",
            [
                ("name_sf", name),
                ("type_sf", "any"),
                ("any_obj_filter_sf", "2"),
            ],
        )
        if not isinstance(payload, dict):
            raise SLAPIError("SL stop search returned an unexpected response.")
        return payload

    async def sites(self) -> list[SiteRecord]:
        async with self._sites_lock:
            if self._sites is not None and time.monotonic() - self._sites_at < CATALOG_TTL_SECONDS:
                return self._sites
            payload = await self._get(f"{TRANSPORT_BASE}/sites", [("expand", "true")])
            if not isinstance(payload, list):
                raise SLAPIError("SL sites API returned an unexpected response.")
            records = [site for raw in payload if (site := parse_site(raw)) is not None]
            if not records:
                raise SLAPIError("SL sites API returned no usable stops.")
            self._sites = records
            self._sites_at = time.monotonic()
            logger.info("Loaded %s SL sites", len(records))
            return records

    async def area_modes(self) -> dict[int, set[str]]:
        """Map stop-area id to transport modes. Loads the full stop-point catalog once."""
        async with self._area_lock:
            if self._area_modes is not None and time.monotonic() - self._area_at < CATALOG_TTL_SECONDS:
                return self._area_modes
            payload = await self._get(f"{TRANSPORT_BASE}/stop-points")
            if not isinstance(payload, list):
                raise SLAPIError("SL stop-points API returned an unexpected response.")
            mapping: dict[int, set[str]] = {}
            for point in payload:
                if not isinstance(point, dict):
                    continue
                area = point.get("stop_area")
                if not isinstance(area, dict) or not isinstance(area.get("id"), int):
                    continue
                mode = AREA_TYPE_TO_MODE.get(str(area.get("type") or ""))
                if mode is None:
                    continue
                mapping.setdefault(area["id"], set()).add(mode)
            self._area_modes = mapping
            self._area_at = time.monotonic()
            logger.info("Loaded transport modes for %s SL stop areas", len(mapping))
            return mapping

    async def lines(self) -> list[dict[str, object]]:
        async with self._lines_lock:
            if self._lines is not None and time.monotonic() - self._lines_at < CATALOG_TTL_SECONDS:
                return self._lines
            payload = await self._get(
                f"{TRANSPORT_BASE}/lines",
                [("transport_authority_id", str(SL_AUTHORITY_ID))],
            )
            if not isinstance(payload, dict):
                raise SLAPIError("SL lines API returned an unexpected response.")
            rows: list[dict[str, object]] = []
            for mode_name, items in payload.items():
                if not isinstance(items, list):
                    continue
                for item in items:
                    if not isinstance(item, dict) or not isinstance(item.get("id"), int):
                        continue
                    rows.append(
                        {
                            "id": item["id"],
                            "designation": str(item.get("designation") or ""),
                            "transport_mode": str(item.get("transport_mode") or mode_name).upper(),
                            "name": str(item.get("name") or ""),
                            "group_of_lines": str(item.get("group_of_lines") or ""),
                        }
                    )
            self._lines = rows
            self._lines_at = time.monotonic()
            logger.info("Loaded %s SL lines", len(rows))
            return rows

    async def resolve_line_ids(self, line: str, modes: list[str]) -> list[int]:
        rows = await self.lines()
        wanted = set(modes)
        key = norm_name(line)
        by_designation: list[int] = []
        by_id: list[int] = []
        grouped: list[int] = []
        for row in rows:
            mode = str(row["transport_mode"])
            if wanted and mode not in wanted:
                continue
            line_id = int(row["id"])
            if norm_name(str(row["designation"])) == key:
                by_designation.append(line_id)
            elif str(row["id"]) == line.strip():
                by_id.append(line_id)
            elif key and (norm_name(str(row["group_of_lines"])) == key or norm_name(str(row["name"])) == key):
                grouped.append(line_id)
        # A passenger line number is a designation. Fall back to the numeric id
        # only when no designation matched, so "18" cannot pull in another line
        # whose internal id happens to be 18.
        ids = list(dict.fromkeys(by_designation or by_id or grouped))
        if not ids and line.strip().isdigit() and not wanted:
            return [int(line.strip())]
        if not ids:
            raise SLAPIError(f"No SL line matches {line!r}.")
        if len(ids) > 15:
            raise SLAPIError(f"{line!r} matches {len(ids)} lines. Pass a line designation such as '18'.")
        return ids

    async def departures(
        self,
        site_id: int,
        *,
        transport: str | None,
        line_id: int | None,
        direction: int | None,
        forecast_minutes: int,
    ) -> dict:
        params = [("forecast", str(forecast_minutes))]
        if transport:
            params.append(("transport", transport))
        if line_id is not None:
            params.append(("line", str(line_id)))
        if direction is not None:
            params.append(("direction", str(direction)))
        payload = await self._get(f"{TRANSPORT_BASE}/sites/{site_id}/departures", params)
        if not isinstance(payload, dict):
            raise SLAPIError(f"SL departures for site {site_id} were not a JSON object.")
        return payload

    async def deviations(
        self,
        *,
        future: bool,
        site_ids: list[int],
        line_ids: list[int],
        modes: list[str],
    ) -> list[dict]:
        sites = tuple(sorted(set(site_ids)))
        lines = tuple(sorted(set(line_ids)))
        mode_list = tuple(dict.fromkeys(modes))
        cache_key = (future, sites, lines, mode_list)
        async with self._deviation_lock:
            cached = self._deviations.get(cache_key)
            if cached is not None and time.monotonic() - cached[0] < DEVIATION_TTL_SECONDS:
                return cached[1]
            params: list[tuple[str, str]] = []
            if future:
                params.append(("future", "true"))
            params.extend(("site", str(site_id)) for site_id in sites)
            params.extend(("line", str(line_id)) for line_id in lines)
            params.extend(("transport_mode", mode) for mode in mode_list)
            payload = await self._get(f"{DEVIATIONS_BASE}/messages", params)
            if not isinstance(payload, list):
                raise SLAPIError("SL deviations API returned an unexpected response.")
            messages = [item for item in payload if isinstance(item, dict)]
            self._deviations[cache_key] = (time.monotonic(), messages)
            return messages

    async def journeys(self, params: dict[str, str]) -> dict:
        payload = await self._get(f"{JOURNEY_BASE}/trips", list(params.items()))
        if not isinstance(payload, dict):
            raise SLAPIError("SL journey planner returned an unexpected response.")
        return payload
