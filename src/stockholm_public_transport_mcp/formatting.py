"""Turn SL JSON into the models the tools return."""

from datetime import datetime, timedelta

from stockholm_public_transport_mcp.errors import SLAPIError
from stockholm_public_transport_mcp.models import (
    Departure,
    DepartureBoard,
    Disruption,
    DisruptionReport,
    JourneyLeg,
    JourneyOption,
    JourneyPlan,
    StopDeviation,
    StopMatch,
    StopSearchResult,
)
from stockholm_public_transport_mcp.places import (
    PRODUCT_CLASS_TO_MODE,
    STOCKHOLM,
    site_id_from_gid,
)

# Departures that have already left are noise on a live board.
_HIDE_STATES = {"DEPARTED", "PASSED", "MISSED", "ASSUMEDDEPARTED"}


def parse_sl_time(value: object) -> datetime | None:
    """Parse an SL timestamp.

    Transport API datetimes are naive Stockholm local time. Journey Planner
    datetimes include a ``Z`` or an offset.
    """
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=STOCKHOLM)
    return parsed


def stockholm_iso(value: object) -> str | None:
    parsed = parse_sl_time(value)
    if parsed is None:
        if isinstance(value, str) and value.strip():
            return value.strip()
        return None
    return parsed.astimezone(STOCKHOLM).isoformat(timespec="seconds")


def delay_minutes(scheduled: object, expected: object) -> int | None:
    """Whole minutes late. Negative means early. 30 seconds or more rounds up."""
    start = parse_sl_time(scheduled)
    end = parse_sl_time(expected)
    if start is None or end is None:
        return None
    seconds = (end - start).total_seconds()
    sign = 1 if seconds >= 0 else -1
    return sign * int(abs(seconds) / 60 + 0.5)


def message_texts(payload: dict) -> list[str]:
    texts: list[str] = []
    messages = payload.get("systemMessages")
    if not isinstance(messages, list):
        return texts
    for message in messages:
        if not isinstance(message, dict):
            continue
        text = " ".join(str(message.get("text") or "").split())
        if text and text not in texts:
            texts.append(text)
    return texts


def _modes_from_classes(product_classes: object) -> list[str]:
    if not isinstance(product_classes, list):
        return []
    modes: list[str] = []
    for product_class in product_classes:
        mode = PRODUCT_CLASS_TO_MODE.get(product_class)
        if mode and mode not in modes:
            modes.append(mode.lower())
    return modes


def present_search(query: str, payload: dict, *, limit: int) -> StopSearchResult:
    locations = payload.get("locations")
    if not isinstance(locations, list):
        locations = []
    stops = [location for location in locations if isinstance(location, dict)]
    stops = [location for location in stops if location.get("type") in {None, "stop"}]

    def rank(location: dict) -> tuple[bool, int]:
        try:
            quality = int(location.get("matchQuality") or 0)
        except (TypeError, ValueError):
            quality = 0
        return location.get("isBest") is not True, -quality

    stops.sort(key=rank)
    matches: list[StopMatch] = []
    for location in stops[:limit]:
        raw_id = location.get("id")
        journey_id = str(raw_id) if raw_id is not None else None
        site_id = None
        if isinstance(raw_id, int) or (isinstance(raw_id, str) and raw_id.isdigit()):
            site_id = site_id_from_gid(int(raw_id))
        coord = location.get("coord")
        latitude = None
        longitude = None
        if isinstance(coord, list) and len(coord) >= 2:
            try:
                latitude = float(coord[0])
                longitude = float(coord[1])
            except (TypeError, ValueError):
                latitude = None
                longitude = None
        parent = location.get("parent") if isinstance(location.get("parent"), dict) else {}
        quality = location.get("matchQuality")
        matches.append(
            StopMatch(
                name=str(location.get("disassembledName") or location.get("name") or query),
                site_id=site_id,
                journey_id=journey_id,
                latitude=latitude,
                longitude=longitude,
                locality=str(parent["name"]) if parent.get("name") else None,
                match_quality=int(quality) if isinstance(quality, int) else None,
                best_match=location.get("isBest") is True,
                transport_modes=_modes_from_classes(location.get("productClasses")),
            )
        )
    notice = None
    if not matches:
        texts = message_texts(payload)
        notice = texts[0] if texts else f"No SL stops found for {query!r}."
    return StopSearchResult(query=query, matches=matches, notice=notice)


def _deviation_lines(raw: object) -> list[str]:
    if isinstance(raw, str) and raw.strip():
        return [raw.strip()]
    if not isinstance(raw, list):
        return []
    lines: list[str] = []
    for item in raw:
        if isinstance(item, str) and item.strip():
            lines.append(item.strip())
            continue
        if not isinstance(item, dict):
            continue
        consequence = str(item.get("consequence") or "").strip()
        text = str(item.get("message") or "").strip()
        if consequence and text:
            lines.append(f"{consequence}: {text}")
        elif text:
            lines.append(text)
        elif consequence:
            lines.append(consequence)
    return lines


def _is_cancelled(state: str, raw_deviations: object, journey_state: object) -> bool:
    if state == "CANCELLED" or journey_state == "CANCELLED":
        return True
    if not isinstance(raw_deviations, list):
        return False
    return any(
        isinstance(item, dict) and str(item.get("consequence") or "").upper() == "CANCELLED" for item in raw_deviations
    )


def _within_window(
    when: datetime | None,
    *,
    now: datetime,
    forecast_minutes: int,
    cancelled: bool,
) -> bool:
    if when is None:
        return True
    local_now = now.astimezone(STOCKHOLM)
    latest = local_now + timedelta(minutes=forecast_minutes)
    earliest = local_now - timedelta(minutes=30 if cancelled else 2)
    return earliest <= when.astimezone(STOCKHOLM) <= latest


def present_departures(
    payload: dict,
    *,
    site_id: int,
    site_name: str | None,
    forecast_minutes: int,
    now: datetime,
    limit: int,
    modes: set[str] | None = None,
    distance_meters: int | None = None,
) -> DepartureBoard:
    raw_departures = payload.get("departures")
    if not isinstance(raw_departures, list):
        raw_departures = []
    if not site_name:
        for item in raw_departures:
            if isinstance(item, dict):
                area = item.get("stop_area")
                if isinstance(area, dict) and area.get("name"):
                    site_name = str(area["name"])
                    break
    departures: list[Departure] = []
    for item in raw_departures:
        if not isinstance(item, dict):
            continue
        line = item.get("line") if isinstance(item.get("line"), dict) else {}
        mode = str(line.get("transport_mode") or "").upper()
        if modes and mode not in modes:
            continue
        state = str(item.get("state") or "UNKNOWN")
        if state in _HIDE_STATES:
            continue
        journey = item.get("journey") if isinstance(item.get("journey"), dict) else {}
        cancelled = _is_cancelled(state, item.get("deviations"), journey.get("state"))
        expected = item.get("expected")
        scheduled = item.get("scheduled")
        when = parse_sl_time(expected) or parse_sl_time(scheduled)
        if not _within_window(when, now=now, forecast_minutes=forecast_minutes, cancelled=cancelled):
            continue
        stop_point = item.get("stop_point") if isinstance(item.get("stop_point"), dict) else {}
        stop_area = item.get("stop_area") if isinstance(item.get("stop_area"), dict) else {}
        prediction = journey.get("prediction_state")
        if prediction == "NORMAL":
            prediction = None
        platform = stop_point.get("designation")
        departures.append(
            Departure(
                line=str(line.get("designation") or line.get("id") or "?"),
                line_group=str(line["group_of_lines"]) if line.get("group_of_lines") else None,
                transport_mode=mode.lower() or "unknown",
                destination=str(item.get("destination") or item.get("direction") or ""),
                direction=str(item["direction"]) if item.get("direction") else None,
                stop_area=str(stop_area["name"]) if stop_area.get("name") else None,
                platform=str(platform) if platform not in {None, ""} else None,
                scheduled=stockholm_iso(scheduled) or "",
                expected=stockholm_iso(expected),
                delay_minutes=delay_minutes(scheduled, expected),
                state=state,
                display=str(item["display"]) if item.get("display") else None,
                cancelled=cancelled,
                prediction=str(prediction) if prediction else None,
                deviations=_deviation_lines(item.get("deviations")),
            )
        )
        departures.sort(key=_departure_sort_key)
    shown = departures[:limit]
    stop_deviations = _present_stop_deviations(payload.get("stop_deviations"))
    message = None
    if not shown:
        message = f"No departures in the next {forecast_minutes} minutes."
    return DepartureBoard(
        site_id=site_id,
        site_name=site_name or f"Site {site_id}",
        forecast_minutes=forecast_minutes,
        distance_meters=distance_meters,
        departures=shown,
        stop_deviations=stop_deviations,
        message=message,
    )


def _departure_sort_key(departure: Departure) -> datetime:
    """Order by the real instant so a DST offset change cannot reorder the board."""
    parsed = parse_sl_time(departure.expected or departure.scheduled)
    if parsed is None:
        return datetime.max.replace(tzinfo=STOCKHOLM)
    return parsed


def _present_stop_deviations(raw: object) -> list[StopDeviation]:
    if not isinstance(raw, list):
        return []
    deviations: list[StopDeviation] = []
    for item in raw:
        if isinstance(item, str) and item.strip():
            deviations.append(StopDeviation(message=item.strip()))
            continue
        if not isinstance(item, dict):
            continue
        text = str(item.get("message") or "").strip()
        if not text:
            continue
        importance = item.get("importance_level", item.get("importance"))
        deviations.append(
            StopDeviation(
                message=text,
                consequence=str(item["consequence"]) if item.get("consequence") else None,
                importance=int(importance) if isinstance(importance, int) else None,
            )
        )
    return deviations


def _variant(message: dict) -> dict:
    variants = message.get("message_variants")
    if not isinstance(variants, list):
        return {}
    swedish = [variant for variant in variants if isinstance(variant, dict) and variant.get("language") == "sv"]
    chosen = swedish or [variant for variant in variants if isinstance(variant, dict)]
    return chosen[0] if chosen else {}


def present_deviations(messages: list[dict], *, limit: int) -> DisruptionReport:
    items: list[Disruption] = []
    for message in messages:
        if not isinstance(message, dict):
            continue
        variant = _variant(message)
        scope = message.get("scope") if isinstance(message.get("scope"), dict) else {}
        lines: list[str] = []
        modes: list[str] = []
        for line in scope.get("lines") or []:
            if not isinstance(line, dict):
                continue
            designation = str(line.get("designation") or line.get("id") or "").strip()
            if designation:
                lines.append(designation)
            mode = str(line.get("transport_mode") or "").strip()
            if mode and mode not in modes:
                modes.append(mode)
        stops: list[str] = []
        for stop in scope.get("stop_areas") or []:
            if isinstance(stop, dict) and stop.get("name"):
                stops.append(str(stop["name"]))
        publish = message.get("publish") if isinstance(message.get("publish"), dict) else {}
        priority = message.get("priority") if isinstance(message.get("priority"), dict) else {}
        details = " ".join(str(variant.get("details") or "").split())
        if len(details) > 500:
            details = details[:499].rstrip() + "…"
        importance = priority.get("importance_level")
        case_id = message.get("deviation_case_id")
        items.append(
            Disruption(
                id=int(case_id) if isinstance(case_id, int) else 0,
                header=str(variant.get("header") or "Disruption"),
                details=details,
                scope=str(variant["scope_alias"]) if variant.get("scope_alias") else None,
                transport_modes=modes,
                lines=lines,
                stops=stops[:8],
                valid_from=stockholm_iso(publish.get("from")),
                valid_to=stockholm_iso(publish.get("upto")),
                importance=int(importance) if isinstance(importance, int) else None,
                url=str(variant["weblink"]) if variant.get("weblink") else None,
            )
        )
    # Live SL Deviations v1 uses a higher importance_level for more severe
    # messages: withdrawn stops were 7, elevator closures were 2. Sort that
    # way so a limit cannot hide the disruptions passengers need first.
    items.sort(
        key=lambda item: (
            item.importance is None,
            -(item.importance if item.importance is not None else 0),
            item.header,
        )
    )
    return DisruptionReport(total=len(items), disruptions=items[:limit])


def leg_mode(transportation: dict) -> str:
    if not transportation:
        return "transit"
    product = transportation.get("product") if isinstance(transportation.get("product"), dict) else {}
    name = str(product.get("name") or "").casefold()
    product_class = product.get("class")
    if product_class == 100 or any(word in name for word in ("foot", "walk", "gång", "gang")):
        return "walk"
    if "metro" in name or "tunnelbana" in name:
        return "metro"
    if "bus" in name or "buss" in name:
        return "bus"
    if "ferry" in name or "färja" in name or "farja" in name:
        return "ferry"
    if "ship" in name or "båt" in name or "bat" in name:
        return "ship"
    if any(word in name for word in ("train", "tåg", "tag", "pendel")):
        return "train"
    if any(word in name for word in ("tram", "spår", "spar", "lokal")):
        return "tram"
    mapped = PRODUCT_CLASS_TO_MODE.get(product_class)
    if mapped:
        return mapped.lower()
    return "transit"


def _stop_and_platform(node: object) -> tuple[str, str | None]:
    if not isinstance(node, dict):
        return "?", None
    parent = node.get("parent") if isinstance(node.get("parent"), dict) else {}
    # Platform nodes name the stop in parent. Stop, address, and coordinate
    # nodes use parent for the locality, which is "Stockholm" for almost every
    # SL trip and would otherwise render every leg as Stockholm to Stockholm.
    parent_is_stop = parent.get("type") == "stop" or node.get("type") == "platform"
    if parent_is_stop:
        raw_name = parent.get("disassembledName") or parent.get("name") or node.get("name")
    else:
        raw_name = node.get("disassembledName") or node.get("name")
    name = str(raw_name or "?")
    props = node.get("properties") if isinstance(node.get("properties"), dict) else {}
    platform = props.get("platformName") or props.get("platform")
    if platform in {None, ""} and node.get("type") == "platform":
        platform = node.get("disassembledName")
    platform_text = str(platform) if platform not in {None, ""} else None
    return name, platform_text


def _minutes(seconds: object) -> int:
    if isinstance(seconds, bool) or not isinstance(seconds, (int, float)):
        return 0
    return int(abs(seconds) / 60 + 0.5)


def _leg_notes(leg: dict) -> list[str]:
    infos = leg.get("infos")
    if not isinstance(infos, list):
        return []
    notes: list[str] = []
    for info in infos:
        if not isinstance(info, dict):
            continue
        text = ""
        links = info.get("infoLinks")
        if isinstance(links, list) and links and isinstance(links[0], dict):
            text = str(links[0].get("title") or links[0].get("subtitle") or "")
        if not text:
            text = str(info.get("content") or info.get("text") or "")
        text = " ".join(text.split())
        if len(text) > 180:
            text = text[:179].rstrip() + "…"
        if text and text not in notes:
            notes.append(text)
        if len(notes) == 2:
            break
    return notes


def _present_leg(leg: dict) -> JourneyLeg:
    transportation = leg.get("transportation") if isinstance(leg.get("transportation"), dict) else {}
    mode = leg_mode(transportation)
    origin, from_platform = _stop_and_platform(leg.get("origin"))
    destination, to_platform = _stop_and_platform(leg.get("destination"))
    origin_node = leg.get("origin") if isinstance(leg.get("origin"), dict) else {}
    destination_node = leg.get("destination") if isinstance(leg.get("destination"), dict) else {}
    line = None
    headsign = None
    if mode != "walk":
        raw_line = transportation.get("disassembledName") or transportation.get("number")
        line = str(raw_line) if raw_line not in {None, ""} else None
        headsign_node = transportation.get("destination")
        if isinstance(headsign_node, dict) and headsign_node.get("name"):
            headsign = str(headsign_node["name"])
    distance = leg.get("distance")
    distance_meters = int(distance) if isinstance(distance, (int, float)) and not isinstance(distance, bool) else None
    return JourneyLeg(
        mode=mode,
        line=line,
        headsign=headsign,
        from_stop=origin,
        from_platform=None if mode == "walk" else from_platform,
        to_stop=destination,
        to_platform=None if mode == "walk" else to_platform,
        departure_planned=stockholm_iso(origin_node.get("departureTimePlanned")),
        departure_expected=stockholm_iso(origin_node.get("departureTimeEstimated")),
        arrival_planned=stockholm_iso(destination_node.get("arrivalTimePlanned")),
        arrival_expected=stockholm_iso(destination_node.get("arrivalTimeEstimated")),
        duration_minutes=_minutes(leg.get("duration")),
        distance_meters=distance_meters,
        notes=_leg_notes(leg),
    )


def present_journeys(
    payload: dict,
    *,
    origin: str,
    destination: str,
    via: str | None = None,
) -> JourneyPlan:
    notices = message_texts(payload)
    raw_journeys = payload.get("journeys")
    if not isinstance(raw_journeys, list) or not raw_journeys:
        detail = "; ".join(notices) if notices else "No journeys found for this trip."
        raise SLAPIError(detail)
    options: list[JourneyOption] = []
    for journey in raw_journeys:
        if not isinstance(journey, dict):
            continue
        raw_legs = journey.get("legs")
        legs = [_present_leg(leg) for leg in raw_legs if isinstance(leg, dict)] if isinstance(raw_legs, list) else []
        if not legs:
            continue
        realtime = journey.get("tripRtDuration")
        scheduled = journey.get("tripDuration")
        changes = journey.get("interchanges")
        options.append(
            JourneyOption(
                duration_minutes=_minutes(realtime if isinstance(realtime, (int, float)) else scheduled),
                scheduled_duration_minutes=(_minutes(scheduled) if isinstance(scheduled, (int, float)) else None),
                departure=legs[0].departure_expected or legs[0].departure_planned,
                arrival=legs[-1].arrival_expected or legs[-1].arrival_planned,
                changes=changes if isinstance(changes, int) and not isinstance(changes, bool) else 0,
                legs=legs,
            )
        )
    if not options:
        raise SLAPIError("The journey planner returned no usable trips.")
    return JourneyPlan(
        origin=origin,
        destination=destination,
        via=via,
        journeys=options,
        notices=notices,
    )
