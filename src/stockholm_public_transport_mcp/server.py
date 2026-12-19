"""Stockholm SL MCP server.

Tools are read-only calls against SL's open APIs. Logs go to stderr so stdio
transport stays a clean MCP channel.
"""

import asyncio
import logging
import os
import sys
from collections.abc import AsyncIterator
from datetime import datetime
from math import asin, cos, radians, sin, sqrt
from typing import Annotated, NoReturn

from fastmcp import FastMCP
from fastmcp.exceptions import ToolError
from fastmcp.server.lifespan import lifespan
from mcp.types import ToolAnnotations
from pydantic import Field

from stockholm_public_transport_mcp.client import SLClient
from stockholm_public_transport_mcp.errors import PlaceNotFound, SLAPIError
from stockholm_public_transport_mcp.formatting import (
    present_departures,
    present_deviations,
    present_journeys,
    present_search,
)
from stockholm_public_transport_mcp.models import (
    DepartureBoard,
    DisruptionReport,
    JourneyPlan,
    NearbyDepartures,
    NearbyStop,
    NearbyStopsResult,
    SiteRecord,
    StopSearchResult,
)
from stockholm_public_transport_mcp.places import (
    STOCKHOLM,
    choose_location,
    departure_mode_filter,
    gid_from_site_id,
    itd_date,
    itd_time,
    journey_coordinate,
    looks_like_stockholm,
    mot_params,
    norm_name,
    normalize_modes,
    parse_coordinates,
    parse_when,
    require_coordinate,
    require_int,
    site_id_from_gid,
)

logger = logging.getLogger(__name__)

READ_ONLY = ToolAnnotations(
    readOnlyHint=True,
    destructiveHint=False,
    idempotentHint=True,
    openWorldHint=True,
)


@lifespan
async def _lifespan(_server: FastMCP) -> AsyncIterator[dict[str, object]]:
    """Close the shared HTTP client when the MCP server stops."""
    try:
        yield {}
    finally:
        await close_client()


mcp = FastMCP(
    name="Stockholm Public Transport",
    instructions=(
        "Live Stockholm SL public transport: stop search, nearby stops, departures, "
        "disruptions, and journey planning. No API key. Coordinates are "
        "latitude, longitude in WGS84. Site ids such as 9192 for Slussen come from "
        "search_stops. Times are Europe/Stockholm."
    ),
    lifespan=_lifespan,
)

_client: SLClient | None = None


def get_client() -> SLClient:
    global _client
    if _client is None:
        _client = SLClient()
    return _client


def set_client(client: SLClient | None) -> None:
    """Replace the process-wide SL client. Tests use this to inject a mock transport."""
    global _client
    _client = client


async def close_client() -> None:
    """Close and drop the process-wide SL client, if one was created."""
    global _client
    client = _client
    _client = None
    if client is not None:
        await client.aclose()


def _raise_tool(exc: Exception) -> NoReturn:
    raise ToolError(str(exc)) from exc


def transport_settings() -> tuple[str, str, int]:
    """Resolve ``MCP_TRANSPORT`` (stdio or http), ``MCP_HOST``, and the listen port.

    ``MCP_PORT`` wins. ``PORT`` is the fallback for hosts that inject it.
    """
    raw = os.environ.get("MCP_TRANSPORT", "stdio").strip().lower()
    host = os.environ.get("MCP_HOST", "127.0.0.1").strip() or "127.0.0.1"
    port_name = "MCP_PORT" if os.environ.get("MCP_PORT", "").strip() else "PORT"
    port_text = os.environ.get(port_name, "8000").strip() or "8000"
    try:
        port = int(port_text)
    except ValueError as exc:
        raise ValueError(f"{port_name} must be an integer, got {port_text!r}.") from exc
    if not 1 <= port <= 65535:
        raise ValueError(f"{port_name} must be between 1 and 65535, got {port}.")
    if raw in {"", "stdio"}:
        return "stdio", host, port
    if raw in {"http", "streamable-http", "streamable_http"}:
        return "http", host, port
    raise ValueError("MCP_TRANSPORT must be 'stdio' or 'http'.")


def _site_from_catalog_matches(sites: list[SiteRecord], query: str) -> SiteRecord:
    key = norm_name(query)
    matches: list[SiteRecord] = []
    for site in sites:
        names = [site.name, *site.aliases]
        if site.abbreviation:
            names.append(site.abbreviation)
        if any(norm_name(name) == key for name in names):
            matches.append(site)
    if not matches:
        raise PlaceNotFound(f"No SL stop found for {query!r}.")
    if len(matches) > 1:
        labels = [f"{site.name} (site {site.id})" for site in matches[:5]]
        listed = "; ".join(labels)
        raise SLAPIError(f"Multiple stops match {query!r}: {listed}. Use search_stops and pass a site id.")
    return matches[0]


def _site_id_from_location(location: dict, query: str) -> tuple[int, str]:
    raw_id = location.get("id")
    if not (isinstance(raw_id, int) or (isinstance(raw_id, str) and raw_id.isdigit())):
        raise PlaceNotFound(f"SL stop search did not return an id for {query!r}.")
    site_id = site_id_from_gid(int(raw_id))
    if site_id is None:
        raise PlaceNotFound(f"Could not map {query!r} to an SL site id.")
    label = str(location.get("disassembledName") or location.get("name") or query)
    return site_id, label


async def _resolve_site(site: str) -> tuple[int, str | None]:
    text = site.strip()
    if not text:
        raise ValueError("site is required. Pass a stop name or site id such as 'Slussen' or '9192'.")
    if parse_coordinates(text) is not None:
        raise ValueError(
            "site must be a stop name or site id, not coordinates. Use get_departures_near_location for coordinates."
        )
    if text.isdigit():
        number = int(text)
        if number >= 1_000_000_000:
            site_id = site_id_from_gid(number)
            if site_id is None:
                raise PlaceNotFound(f"Could not read an SL site id from {text}.")
            return site_id, None
        if number <= 0:
            raise ValueError("site id must be a positive integer.")
        return number, None

    payload = await get_client().stop_finder(text)
    locations = payload.get("locations")
    found = [item for item in locations if isinstance(item, dict)] if isinstance(locations, list) else []
    if found:
        try:
            chosen = choose_location(found, text)
        except PlaceNotFound:
            chosen = None
        if chosen is not None:
            return _site_id_from_location(chosen, text)
    catalog = await get_client().sites()
    match = _site_from_catalog_matches(catalog, text)
    return match.id, match.name


async def _resolve_journey_place(place: str, *, allow_coordinates: bool) -> tuple[str, str, str]:
    """Return Journey Planner ``(type, name, label)``."""
    text = place.strip()
    if not text:
        raise ValueError("A place name, site id, or 'latitude, longitude' is required.")
    coordinates = parse_coordinates(text)
    if coordinates is not None:
        if not allow_coordinates:
            raise ValueError("via must be a stop name or site id, not coordinates.")
        lat, lon = coordinates
        if not looks_like_stockholm(lat, lon):
            raise ValueError(
                f"Coordinates {text!r} are outside the Stockholm SL area. Use latitude, longitude near Stockholm."
            )
        return "coord", journey_coordinate(lat, lon), f"{lat:.5f}, {lon:.5f}"
    if text.isdigit():
        number = int(text)
        if number >= 1_000_000_000:
            return "any", text, f"stop {text}"
        gid = gid_from_site_id(number)
        return "any", str(gid), f"site {number}"

    payload = await get_client().stop_finder(text)
    locations = payload.get("locations")
    found = [item for item in locations if isinstance(item, dict)] if isinstance(locations, list) else []
    if not found:
        raise PlaceNotFound(f"No SL stop found for {text!r}.")
    chosen = choose_location(found, text)
    raw_id = chosen.get("id")
    if raw_id is None:
        raise PlaceNotFound(f"SL stop search did not return an id for {text!r}.")
    label = str(chosen.get("disassembledName") or chosen.get("name") or text)
    parent = chosen.get("parent") if isinstance(chosen.get("parent"), dict) else {}
    locality = parent.get("name")
    if locality and str(locality) not in label:
        label = f"{label}, {locality}"
    return "any", str(raw_id), label


async def _nearby_sites(
    lat: float,
    lon: float,
    radius_meters: int,
    transport_modes: str | list[str] | None,
    limit: int,
) -> NearbyStopsResult:
    latitude = require_coordinate("lat", lat, -90, 90)
    longitude = require_coordinate("lon", lon, -180, 180)
    radius = require_int("radius_meters", radius_meters, 25, 5000)
    capped = require_int("limit", limit, 1, 25)
    modes = normalize_modes(transport_modes)
    sites = await get_client().sites()
    area_modes = await get_client().area_modes() if modes else {}
    wanted = set(modes)
    ranked: list[tuple[int, SiteRecord, list[str]]] = []
    for site in sites:
        if site.lat is None or site.lon is None:
            continue
        distance = haversine_meters(latitude, longitude, site.lat, site.lon)
        if distance > radius:
            continue
        found: set[str] = set()
        for area_id in site.stop_area_ids:
            found.update(area_modes.get(area_id, set()))
        if wanted and not found.intersection(wanted):
            continue
        ranked.append((distance, site, sorted(mode.lower() for mode in found)))
    ranked.sort(key=lambda item: item[0])
    stops = [
        NearbyStop(
            site_id=site.id,
            name=site.name,
            latitude=site.lat if site.lat is not None else latitude,
            longitude=site.lon if site.lon is not None else longitude,
            distance_meters=distance,
            walk_minutes=walk_minutes(distance),
            transport_modes=site_modes,
            note=site.note,
        )
        for distance, site, site_modes in ranked[:capped]
    ]
    notice = None
    if not looks_like_stockholm(latitude, longitude):
        notice = "These coordinates are outside the usual SL operating area."
    elif not stops:
        notice = f"No SL stops within {radius} meters."
    return NearbyStopsResult(
        latitude=latitude,
        longitude=longitude,
        radius_meters=radius,
        stops=stops,
        notice=notice,
    )


def haversine_meters(lat1: float, lon1: float, lat2: float, lon2: float) -> int:
    lat1_r, lon1_r, lat2_r, lon2_r = (radians(value) for value in (lat1, lon1, lat2, lon2))
    dlat = lat2_r - lat1_r
    dlon = lon2_r - lon1_r
    haversine = sin(dlat / 2) ** 2 + cos(lat1_r) * cos(lat2_r) * sin(dlon / 2) ** 2
    return int(2 * asin(sqrt(haversine)) * 6_371_000)


def walk_minutes(distance_meters: int) -> int:
    if distance_meters <= 40:
        return 0
    return int(distance_meters / 80 + 0.5)


async def _fetch_departure_payloads(
    site_id: int,
    modes: list[str],
    line_ids: list[int],
    direction: int | None,
    forecast_minutes: int,
) -> list[dict]:
    mode_list: list[str | None] = list(modes) or [None]
    line_list: list[int | None] = list(line_ids) or [None]
    pairs = [(mode, line_id) for mode in mode_list for line_id in line_list]
    if len(pairs) > 6:
        raise SLAPIError("Too many line and mode combinations. Filter by one line or one mode.")

    async def one(mode: str | None, line_id: int | None) -> dict:
        return await get_client().departures(
            site_id,
            transport=mode,
            line_id=line_id,
            direction=direction,
            forecast_minutes=forecast_minutes,
        )

    return list(await asyncio.gather(*(one(mode, line_id) for mode, line_id in pairs)))


def _merge_departure_payloads(payloads: list[dict]) -> dict:
    departures: list[dict] = []
    stop_deviations: list[object] = []
    seen_departures: set[tuple[object, ...]] = set()
    seen_messages: set[str] = set()
    for payload in payloads:
        for departure in payload.get("departures") or []:
            if not isinstance(departure, dict):
                continue
            line = departure.get("line") if isinstance(departure.get("line"), dict) else {}
            stop_point = departure.get("stop_point") if isinstance(departure.get("stop_point"), dict) else {}
            key = (
                line.get("id"),
                departure.get("destination"),
                departure.get("scheduled"),
                stop_point.get("designation"),
            )
            if key in seen_departures:
                continue
            seen_departures.add(key)
            departures.append(departure)
        for deviation in payload.get("stop_deviations") or []:
            message = deviation.get("message") if isinstance(deviation, dict) else str(deviation)
            if message in seen_messages:
                continue
            seen_messages.add(str(message))
            stop_deviations.append(deviation)
    return {"departures": departures, "stop_deviations": stop_deviations}


@mcp.tool(annotations=READ_ONLY)
async def search_stops(
    query: Annotated[str, Field(description="Stop name, for example 'Slussen' or 'Odenplan'.")],
    limit: Annotated[int, Field(description="Maximum matches to return, from 1 to 20.")] = 8,
) -> StopSearchResult:
    """Find SL stops by name.

    Returns site ids used by departures and disruptions, plus the journey-planner
    id, coordinates, and which modes serve the stop.
    """
    try:
        text = query.strip()
        if not text:
            raise ValueError("query is required.")
        capped = require_int("limit", limit, 1, 20)
        payload = await get_client().stop_finder(text)
        return present_search(text, payload, limit=capped)
    except (SLAPIError, ValueError) as exc:
        _raise_tool(exc)


@mcp.tool(annotations=READ_ONLY)
async def find_nearby_stops(
    lat: Annotated[float, Field(description="Latitude in WGS84.")],
    lon: Annotated[float, Field(description="Longitude in WGS84.")],
    radius_meters: Annotated[int, Field(description="Search radius in meters, from 25 to 5000.")] = 500,
    transport_mode: Annotated[
        str | list[str] | None,
        Field(description="Optional mode filter: metro, bus, train, tram, ferry, ship, or taxi."),
    ] = None,
    limit: Annotated[int, Field(description="Maximum stops to return, from 1 to 25.")] = 10,
) -> NearbyStopsResult:
    """Find SL sites near a coordinate, closest first.

    The retired SL nearby-stops API is not used. Distance is calculated from the
    Transport API site catalog. A mode filter also loads stop-point types, so the
    first filtered call is slower than an unfiltered one.
    """
    try:
        return await _nearby_sites(lat, lon, radius_meters, transport_mode, limit)
    except (SLAPIError, ValueError) as exc:
        _raise_tool(exc)


@mcp.tool(annotations=READ_ONLY)
async def get_departures(
    site: Annotated[str, Field(description="Stop name or SL site id. Examples: 'Slussen', '9192'.")],
    transport_mode: Annotated[
        str | list[str] | None,
        Field(description="Optional mode filter: metro, bus, train, tram, ferry, ship, or taxi."),
    ] = None,
    line: Annotated[
        str | None,
        Field(description="Optional line designation or line group, for example '18'."),
    ] = None,
    direction: Annotated[int | None, Field(description="Optional direction code, 1 or 2.")] = None,
    forecast_minutes: Annotated[
        int,
        Field(
            description=(
                "Minutes ahead to include, from 5 to 1200. SL may still cap how many "
                "departures it returns per line and direction."
            )
        ),
    ] = 30,
    limit: Annotated[int, Field(description="Maximum departures to return, from 1 to 40.")] = 20,
) -> DepartureBoard:
    """Live departures from one SL stop.

    Includes line, mode, destination, platform, scheduled and expected times,
    delay in minutes, cancellations, and stop-level disruption messages.
    """
    try:
        if direction is not None:
            direction = require_int("direction", direction, 1, 2)
        forecast = require_int("forecast_minutes", forecast_minutes, 5, 1200)
        capped = require_int("limit", limit, 1, 40)
        modes = normalize_modes(transport_mode)
        site_id, site_name = await _resolve_site(site)
        line_ids = await get_client().resolve_line_ids(line, modes) if line else []
        payloads = await _fetch_departure_payloads(site_id, modes, line_ids, direction, forecast)
        merged = _merge_departure_payloads(payloads)
        return present_departures(
            merged,
            site_id=site_id,
            site_name=site_name,
            forecast_minutes=forecast,
            now=datetime.now(STOCKHOLM),
            limit=capped,
            modes=departure_mode_filter(modes) or None,
        )
    except (SLAPIError, ValueError) as exc:
        _raise_tool(exc)


@mcp.tool(annotations=READ_ONLY)
async def get_departures_near_location(
    lat: Annotated[float, Field(description="Latitude in WGS84.")],
    lon: Annotated[float, Field(description="Longitude in WGS84.")],
    radius_meters: Annotated[int, Field(description="Search radius in meters, from 25 to 5000.")] = 300,
    transport_mode: Annotated[
        str | list[str] | None,
        Field(description="Optional mode filter: metro, bus, train, tram, ferry, ship, or taxi."),
    ] = None,
    time_window_minutes: Annotated[
        int,
        Field(description="How many minutes ahead to include, from 5 to 1200."),
    ] = 30,
    max_sites: Annotated[
        int,
        Field(description="How many of the closest sites to query, from 1 to 5."),
    ] = 3,
    limit_per_site: Annotated[int, Field(description="Maximum departures per site, from 1 to 20.")] = 8,
) -> NearbyDepartures:
    """Live departures from the SL stops closest to a coordinate.

    Queries only the closest few sites so a single call stays within SL's fair use.
    """
    try:
        forecast = require_int("time_window_minutes", time_window_minutes, 5, 1200)
        site_cap = require_int("max_sites", max_sites, 1, 5)
        per_site = require_int("limit_per_site", limit_per_site, 1, 20)
        nearby = await _nearby_sites(lat, lon, radius_meters, transport_mode, site_cap)
        modes = normalize_modes(transport_mode)
        boards: list[DepartureBoard] = []

        async def one(stop: NearbyStop) -> DepartureBoard:
            try:
                payloads = await _fetch_departure_payloads(stop.site_id, modes, [], None, forecast)
                merged = _merge_departure_payloads(payloads)
                return present_departures(
                    merged,
                    site_id=stop.site_id,
                    site_name=stop.name,
                    forecast_minutes=forecast,
                    now=datetime.now(STOCKHOLM),
                    limit=per_site,
                    modes=departure_mode_filter(modes) or None,
                    distance_meters=stop.distance_meters,
                )
            except SLAPIError as exc:
                return DepartureBoard(
                    site_id=stop.site_id,
                    site_name=stop.name,
                    forecast_minutes=forecast,
                    distance_meters=stop.distance_meters,
                    error=str(exc),
                )

        if nearby.stops:
            boards = list(await asyncio.gather(*(one(stop) for stop in nearby.stops)))
        failed = [board for board in boards if board.error]
        if boards and len(failed) == len(boards):
            raise SLAPIError("; ".join(board.error or "departure lookup failed" for board in failed))
        notice = nearby.notice
        if not nearby.stops:
            notice = nearby.notice or f"No SL stops within {nearby.radius_meters} meters."
        return NearbyDepartures(
            latitude=nearby.latitude,
            longitude=nearby.longitude,
            radius_meters=nearby.radius_meters,
            forecast_minutes=forecast,
            sites=boards,
            notice=notice,
        )
    except (SLAPIError, ValueError) as exc:
        _raise_tool(exc)


@mcp.tool(annotations=READ_ONLY)
async def get_deviations(
    transport_mode: Annotated[
        str | list[str] | None,
        Field(description="Optional mode filter: metro, bus, train, tram, ferry, ship, or taxi."),
    ] = None,
    line: Annotated[
        str | None,
        Field(description="Optional line designation or line group, for example '18' or '19'."),
    ] = None,
    site: Annotated[
        str | None,
        Field(description="Optional stop name or site id, for example 'Slussen' or '9192'."),
    ] = None,
    future: Annotated[
        bool,
        Field(description="Include disruptions that have not started yet. Default is current only."),
    ] = False,
    limit: Annotated[int, Field(description="Maximum messages to return, from 1 to 40.")] = 15,
) -> DisruptionReport:
    """Current SL traffic disruptions, optionally filtered by mode, line, or stop.

    Messages are the Swedish passenger text. ``importance`` is SL's
    importance_level: a higher value is more severe and is returned first.
    Results are cached for about 45 seconds.
    """
    try:
        capped = require_int("limit", limit, 1, 40)
        modes = normalize_modes(transport_mode)
        line_ids = await get_client().resolve_line_ids(line, modes) if line else []
        site_ids: list[int] = []
        if site:
            site_id, _name = await _resolve_site(site)
            site_ids.append(site_id)
        messages = await get_client().deviations(
            future=future,
            site_ids=site_ids,
            line_ids=line_ids,
            modes=modes,
        )
        return present_deviations(messages, limit=capped)
    except (SLAPIError, ValueError) as exc:
        _raise_tool(exc)


@mcp.tool(annotations=READ_ONLY)
async def plan_journey(
    origin: Annotated[
        str,
        Field(description="Origin stop name, site id, or 'latitude, longitude'."),
    ],
    destination: Annotated[
        str,
        Field(description="Destination stop name, site id, or 'latitude, longitude'."),
    ],
    via: Annotated[str | None, Field(description="Optional via stop name or site id.")] = None,
    when: Annotated[
        str | None,
        Field(
            description=(
                "Departure time, or arrival time when arrive_by is true. HH:MM (today, Stockholm) or ISO 8601."
            )
        ),
    ] = None,
    arrive_by: Annotated[bool, Field(description="Treat when as the desired arrival time.")] = False,
    transport_mode: Annotated[
        str | list[str] | None,
        Field(description="Optional modes to allow: metro, bus, train, tram, ferry, ship, or taxi."),
    ] = None,
    number_of_trips: Annotated[
        int,
        Field(description="How many public-transport options to ask for, from 1 to 3."),
    ] = 3,
    max_changes: Annotated[int | None, Field(description="Maximum transfers, from 0 to 9.")] = None,
    route_type: Annotated[
        str,
        Field(description="leasttime, leastinterchange, or leastwalking."),
    ] = "leasttime",
    language: Annotated[str, Field(description="sv or en. Disruption notes are authored in Swedish.")] = "sv",
) -> JourneyPlan:
    """Plan an SL journey between stops, place names, or coordinates.

    Names are resolved through the journey planner so ambiguous names are not
    guessed. Each option lists walks and rides with planned and expected times.
    """
    try:
        trips = require_int("number_of_trips", number_of_trips, 1, 3)
        if max_changes is not None:
            max_changes = require_int("max_changes", max_changes, 0, 9)
        route = route_type.strip().lower()
        if route not in {"leasttime", "leastinterchange", "leastwalking"}:
            raise ValueError("route_type must be leasttime, leastinterchange, or leastwalking.")
        lang = language.strip().lower()
        if lang not in {"sv", "en"}:
            raise ValueError("language must be sv or en.")
        if arrive_by and not (when and when.strip()):
            raise ValueError("arrive_by requires when. Pass the arrival time as HH:MM or an ISO datetime.")
        modes = normalize_modes(transport_mode)
        mode_flags = mot_params(modes)
        origin_type, origin_name, origin_label = await _resolve_journey_place(origin, allow_coordinates=True)
        destination_type, destination_name, destination_label = await _resolve_journey_place(
            destination, allow_coordinates=True
        )
        via_label = None
        params: dict[str, str] = {
            "type_origin": origin_type,
            "name_origin": origin_name,
            "type_destination": destination_type,
            "name_destination": destination_name,
            "calc_number_of_trips": str(trips),
            "language": lang,
            "gen_c": "false",
            "route_type": route,
        }
        if via:
            via_type, via_name, via_label = await _resolve_journey_place(via, allow_coordinates=False)
            params["type_via"] = via_type
            params["name_via"] = via_name
        if when:
            moment = parse_when(when, now=datetime.now(STOCKHOLM))
            params["itd_date"] = itd_date(moment)
            params["itd_time"] = itd_time(moment)
            params["itd_trip_date_time_dep_arr"] = "arr" if arrive_by else "dep"
            params["calc_one_direction"] = "true"
        if max_changes is not None:
            params["max_changes"] = str(max_changes)
        params.update(mode_flags)
        payload = await get_client().journeys(params)
        return present_journeys(
            payload,
            origin=origin_label,
            destination=destination_label,
            via=via_label,
        )
    except (SLAPIError, ValueError) as exc:
        _raise_tool(exc)


def main() -> None:
    """Start stdio (default) or Streamable HTTP when ``MCP_TRANSPORT=http``."""
    level_name = os.environ.get("LOG_LEVEL", "INFO").upper()
    level = getattr(logging, level_name, logging.INFO)
    logging.basicConfig(
        level=level,
        stream=sys.stderr,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    # httpx logs each request URL at INFO, including stop-finder queries and coordinates.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    transport, host, port = transport_settings()
    if transport == "http":
        logger.info("Starting Streamable HTTP MCP on http://%s:%s/mcp", host, port)
        mcp.run(transport="http", host=host, port=port, show_banner=False)
        return
    # The banner writes to stdout and would corrupt the stdio MCP channel.
    mcp.run(transport="stdio", show_banner=False)


if __name__ == "__main__":
    main()
