"""Parsing and stop-choice rules shared by the tools.

Journey Planner v2 coordinates are ``longitude:latitude:WGS84[dd.ddddd]``.
``itd_date`` / ``itd_time`` are Stockholm local time as YYYYMMDD and HHMM.
"""

import re
from datetime import datetime
from zoneinfo import ZoneInfo

from stockholm_public_transport_mcp.errors import AmbiguousPlace, PlaceNotFound

STOCKHOLM = ZoneInfo("Europe/Stockholm")

# Site gids from /sites and Journey Planner stop ids share this prefix.
# Live example: Slussen site 9192 has gid 9091001000009192.
GID_BASE = 9_091_001_000_000_000

MODE_ALIASES = {
    "metro": "METRO",
    "tunnelbana": "METRO",
    "subway": "METRO",
    "t-bana": "METRO",
    "tbana": "METRO",
    "bus": "BUS",
    "buss": "BUS",
    "buses": "BUS",
    "tram": "TRAM",
    "sparvagn": "TRAM",
    "spårvagn": "TRAM",
    "train": "TRAIN",
    "tag": "TRAIN",
    "tåg": "TRAIN",
    "pendeltag": "TRAIN",
    "pendeltåg": "TRAIN",
    "rail": "TRAIN",
    "commuter": "TRAIN",
    "ferry": "FERRY",
    "farja": "FERRY",
    "färja": "FERRY",
    "ship": "SHIP",
    "boat": "SHIP",
    "bat": "SHIP",
    "båt": "SHIP",
    "taxi": "TAXI",
}

# Stop-area types from the Transport API /stop-points payload.
AREA_TYPE_TO_MODE = {
    "BUSTERM": "BUS",
    "METROSTN": "METRO",
    "TRAMSTN": "TRAM",
    "RAILWSTN": "TRAIN",
    "SHIPBER": "SHIP",
    "FERRYBER": "FERRY",
    "TAXITERM": "TAXI",
}

# Journey Planner product.class values documented for incl_mot_*.
PRODUCT_CLASS_TO_MODE = {
    0: "TRAIN",
    2: "METRO",
    4: "TRAM",
    5: "BUS",
    9: "FERRY",
    10: "BUS",
    14: "TRAIN",
    19: "BUS",
}

_COORDINATES = re.compile(r"^\s*(-?\d+(?:\.\d+)?)\s*[, ]\s*(-?\d+(?:\.\d+)?)\s*$")
_CLOCK = re.compile(r"^(\d{1,2}):(\d{2})$")

MOT_BY_MODE = {
    "incl_mot_0": "TRAIN",
    "incl_mot_2": "METRO",
    "incl_mot_4": "TRAM",
    "incl_mot_5": "BUS",
    "incl_mot_9": "FERRY",
    "incl_mot_10": "BUS",
    "incl_mot_14": "TRAIN",
    "incl_mot_19": "BUS",
}


def norm_name(value: str) -> str:
    """Compare stop names without case, spaces, or punctuation."""
    return "".join(char for char in value.casefold() if char.isalnum())


def site_id_from_gid(gid: int) -> int | None:
    if gid < GID_BASE:
        return None
    site_id = gid - GID_BASE
    if 0 < site_id < 10_000_000:
        return site_id
    return None


def gid_from_site_id(site_id: int) -> int:
    if isinstance(site_id, bool) or not isinstance(site_id, int) or not 0 < site_id < 10_000_000:
        raise ValueError(f"Invalid SL site id {site_id!r}.")
    return GID_BASE + site_id


def require_int(name: str, value: int, low: int, high: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        raise ValueError(f"{name} must be an integer from {low} to {high}.")
    return value


def require_coordinate(name: str, value: float, low: float, high: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a number.")
    number = float(value)
    if not low <= number <= high:
        raise ValueError(f"{name} must be between {low} and {high}.")
    return number


def looks_like_stockholm(lat: float, lon: float) -> bool:
    return 58.7 <= lat <= 60.3 and 17.0 <= lon <= 19.6


def parse_coordinates(value: str) -> tuple[float, float] | None:
    """Parse ``latitude, longitude``. Returns None when the text is not a pair."""
    match = _COORDINATES.fullmatch(value.strip())
    if match is None:
        return None
    lat = float(match.group(1))
    lon = float(match.group(2))
    if not -90 <= lat <= 90 or not -180 <= lon <= 180:
        raise ValueError(f"Coordinates {value!r} are out of range. Use latitude, longitude.")
    return lat, lon


def journey_coordinate(lat: float, lon: float) -> str:
    return f"{lon:.6f}:{lat:.6f}:WGS84[dd.ddddd]"


def parse_when(value: str, *, now: datetime) -> datetime:
    """Parse HH:MM as today in Stockholm, or an ISO datetime."""
    text = value.strip()
    clock = _CLOCK.fullmatch(text)
    if clock is not None:
        hour = int(clock.group(1))
        minute = int(clock.group(2))
        if hour > 23 or minute > 59:
            raise ValueError(f"Invalid time {value!r}. Use HH:MM in 24-hour time.")
        local_now = now.astimezone(STOCKHOLM)
        return local_now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    normalized = text.replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(normalized)
    except ValueError as exc:
        raise ValueError(f"Invalid datetime {value!r}. Use HH:MM or an ISO datetime such as 2026-12-18T09:00.") from exc
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=STOCKHOLM)
    return parsed.astimezone(STOCKHOLM)


def itd_date(moment: datetime) -> str:
    return moment.astimezone(STOCKHOLM).strftime("%Y%m%d")


def itd_time(moment: datetime) -> str:
    return moment.astimezone(STOCKHOLM).strftime("%H%M")


def normalize_modes(values: str | list[str] | None) -> list[str]:
    if values is None:
        return []
    if isinstance(values, str):
        parts = values.split(",")
    else:
        parts = []
        for value in values:
            parts.extend(str(value).split(","))
    modes: list[str] = []
    for part in parts:
        token = part.strip()
        if not token:
            continue
        mode = MODE_ALIASES.get(token.casefold())
        if mode is None:
            raise ValueError(f"Unknown transport mode {token!r}. Use metro, bus, train, tram, ferry, ship, or taxi.")
        if mode not in modes:
            modes.append(mode)
    return modes


def departure_mode_filter(modes: list[str]) -> set[str]:
    """Modes accepted on a departure board. Ship and ferry share one SL service group."""
    wanted = set(modes)
    if wanted & {"SHIP", "FERRY"}:
        wanted.update({"SHIP", "FERRY"})
    return wanted


def mot_params(modes: list[str]) -> dict[str, str]:
    """Journey Planner mode switches. Empty when the caller wants every mode."""
    if not modes:
        return {}
    wanted = set(modes)
    # Journey Planner v2 has no taxi switch. A taxi-only filter would otherwise
    # turn every incl_mot flag off and return no trips.
    wanted.discard("TAXI")
    if not wanted:
        raise ValueError("Journey planning cannot filter to taxi only. Use metro, bus, train, tram, ferry, or ship.")
    if "SHIP" in wanted or "FERRY" in wanted:
        wanted.update({"SHIP", "FERRY"})
    return {flag: "true" if mode in wanted else "false" for flag, mode in MOT_BY_MODE.items()}


def _quality(location: dict) -> int:
    try:
        return int(location.get("matchQuality") or 0)
    except (TypeError, ValueError):
        return 0


def candidate_label(location: dict) -> str:
    name = str(location.get("disassembledName") or location.get("name") or "Unknown stop")
    raw_id = location.get("id")
    if isinstance(raw_id, int) or (isinstance(raw_id, str) and raw_id.isdigit()):
        site_id = site_id_from_gid(int(raw_id))
        if site_id is not None:
            return f"{name} (site {site_id})"
    return f"{name} ({raw_id})"


def choose_location(locations: list[dict], query: str) -> dict:
    """Pick one stop-finder hit, or raise when the name is ambiguous."""
    stops = [location for location in locations if location.get("type") == "stop"]
    if not stops:
        stops = [location for location in locations if location.get("type") != "platform"]
    if not stops:
        raise PlaceNotFound(f"No SL stop found for {query!r}.")

    key = norm_name(query)
    exact = [
        location
        for location in stops
        if norm_name(str(location.get("disassembledName") or "")) == key
        or norm_name(str(location.get("name") or "")) == key
    ]
    if len(exact) == 1:
        return exact[0]
    if len(exact) > 1:
        flagged = [location for location in exact if location.get("isBest") is True]
        if len(flagged) == 1:
            return flagged[0]
        raise AmbiguousPlace(query, [candidate_label(location) for location in exact[:5]])

    flagged = [location for location in stops if location.get("isBest") is True]
    if len(flagged) == 1:
        return flagged[0]
    if len(flagged) > 1:
        raise AmbiguousPlace(query, [candidate_label(location) for location in flagged[:5]])

    ranked = sorted(stops, key=_quality, reverse=True)
    if len(ranked) == 1 or _quality(ranked[0]) >= _quality(ranked[1]) + 40:
        return ranked[0]
    raise AmbiguousPlace(query, [candidate_label(location) for location in ranked[:5]])
