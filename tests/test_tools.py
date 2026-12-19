from datetime import datetime, timedelta

import httpx
import pytest
from fastmcp import Client
from fastmcp.exceptions import ToolError

from stockholm_public_transport_mcp.client import SLClient
from stockholm_public_transport_mcp.places import STOCKHOLM
from stockholm_public_transport_mcp.server import (
    find_nearby_stops,
    get_departures,
    get_departures_near_location,
    get_deviations,
    mcp,
    plan_journey,
    search_stops,
    set_client,
    transport_settings,
)

SLUSSEN = {
    "id": "9091001000009192",
    "name": "Stockholm, Slussen",
    "disassembledName": "Slussen",
    "coord": [59.320316, 18.072451],
    "type": "stop",
    "matchQuality": 1000,
    "isBest": True,
    "productClasses": [2, 5],
    "parent": {"name": "Stockholm"},
}
TCENTRALEN = {
    "id": "9091001000009001",
    "name": "Stockholm, T-Centralen",
    "disassembledName": "T-Centralen",
    "coord": [59.331375, 18.060433],
    "type": "stop",
    "matchQuality": 1000,
    "isBest": True,
    "productClasses": [0, 2],
    "parent": {"name": "Stockholm"},
}


def _soon(minutes: int) -> str:
    moment = datetime.now(STOCKHOLM) + timedelta(minutes=minutes)
    return moment.strftime("%Y-%m-%dT%H:%M:%S")


def _install(handler) -> httpx.AsyncClient:
    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    set_client(SLClient(http, retry_delay=0))
    return http


@pytest.fixture(autouse=True)
def _reset_client():
    yield
    set_client(None)


def test_transport_settings(monkeypatch):
    for name in ("MCP_TRANSPORT", "MCP_HOST", "MCP_PORT", "PORT", "HOST"):
        monkeypatch.delenv(name, raising=False)
    assert transport_settings() == ("stdio", "127.0.0.1", 8000)
    monkeypatch.setenv("HOST", "0.0.0.0")
    monkeypatch.setenv("PORT", "8765")
    assert transport_settings() == ("stdio", "127.0.0.1", 8765)
    monkeypatch.setenv("MCP_TRANSPORT", "http")
    monkeypatch.setenv("MCP_HOST", "127.0.0.1")
    monkeypatch.setenv("MCP_PORT", "9001")
    assert transport_settings() == ("http", "127.0.0.1", 9001)
    monkeypatch.setenv("MCP_TRANSPORT", "streamable-http")
    assert transport_settings()[0] == "http"
    monkeypatch.setenv("MCP_TRANSPORT", "websocket")
    with pytest.raises(ValueError, match="MCP_TRANSPORT"):
        transport_settings()
    monkeypatch.setenv("MCP_TRANSPORT", "http")
    monkeypatch.setenv("MCP_PORT", "nope")
    with pytest.raises(ValueError, match="MCP_PORT"):
        transport_settings()


@pytest.mark.asyncio
async def test_registered_tools_are_read_only():
    async with Client(mcp) as client:
        tools = await client.list_tools()
    names = {tool.name for tool in tools}
    assert names == {
        "search_stops",
        "find_nearby_stops",
        "get_departures",
        "get_departures_near_location",
        "get_deviations",
        "plan_journey",
    }
    for tool in tools:
        annotations = tool.annotations
        assert annotations is not None
        payload = annotations.model_dump(by_alias=True)
        assert payload["readOnlyHint"] is True
        assert payload["destructiveHint"] is False
        assert payload["idempotentHint"] is True
        assert payload["openWorldHint"] is True


@pytest.mark.asyncio
async def test_search_and_departures_for_a_named_stop():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/stop-finder"):
            assert request.url.params["name_sf"] == "Slussen"
            assert request.url.params["any_obj_filter_sf"] == "2"
            return httpx.Response(200, json={"locations": [SLUSSEN]})
        assert request.url.path == "/v1/sites/9192/departures"
        assert request.url.params["forecast"] == "30"
        assert request.url.params["transport"] == "METRO"
        return httpx.Response(
            200,
            json={
                "departures": [
                    {
                        "destination": "Hässelby strand",
                        "direction": "Hässelby strand",
                        "state": "EXPECTED",
                        "display": "4 min",
                        "scheduled": _soon(4),
                        "expected": _soon(6),
                        "stop_area": {"name": "Slussen"},
                        "stop_point": {"designation": "1"},
                        "line": {
                            "id": 19,
                            "designation": "19",
                            "transport_mode": "METRO",
                            "group_of_lines": "Tunnelbanans gröna linje",
                        },
                        "journey": {"state": "EXPECTED", "prediction_state": "NORMAL"},
                        "deviations": [],
                    }
                ],
                "stop_deviations": [],
            },
        )

    http = _install(handler)
    try:
        found = await search_stops("Slussen", limit=3)
        assert found.matches[0].site_id == 9192
        board = await get_departures("Slussen", transport_mode="metro", forecast_minutes=30)
    finally:
        await http.aclose()
    assert board.site_id == 9192
    assert board.site_name == "Slussen"
    assert board.departures[0].line == "19"
    assert board.departures[0].transport_mode == "metro"
    assert board.departures[0].platform == "1"
    assert board.departures[0].delay_minutes == 2


@pytest.mark.asyncio
async def test_nearby_radius_mode_filter_and_departures():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v1/sites":
            assert request.url.params["expand"] == "true"
            return httpx.Response(
                200,
                json=[
                    {
                        "id": 9192,
                        "gid": 9091001000009192,
                        "name": "Slussen",
                        "lat": 59.32032,
                        "lon": 18.07245,
                        "stop_areas": [1011],
                    },
                    {
                        "id": 1002,
                        "gid": 9091001000001002,
                        "name": "Far away",
                        "lat": 59.40,
                        "lon": 18.20,
                        "stop_areas": [50],
                    },
                    {
                        "id": 2000,
                        "gid": 9091001000002000,
                        "name": "Bus only",
                        "lat": 59.32040,
                        "lon": 18.07250,
                        "stop_areas": [60],
                    },
                ],
            )
        if request.url.path == "/v1/stop-points":
            return httpx.Response(
                200,
                json=[
                    {"stop_area": {"id": 1011, "type": "METROSTN"}},
                    {"stop_area": {"id": 60, "type": "BUSTERM"}},
                ],
            )
        if request.url.path == "/v1/sites/9192/departures":
            return httpx.Response(
                200,
                json={
                    "departures": [
                        {
                            "destination": "Hagsätra",
                            "state": "EXPECTED",
                            "scheduled": _soon(3),
                            "expected": _soon(3),
                            "line": {"designation": "19", "transport_mode": "METRO"},
                            "stop_point": {"designation": "2"},
                            "deviations": [],
                        }
                    ],
                    "stop_deviations": [],
                },
            )
        raise AssertionError(request.url.path)

    http = _install(handler)
    try:
        nearby = await find_nearby_stops(59.32032, 18.07245, radius_meters=400, transport_mode="metro")
        assert [stop.name for stop in nearby.stops] == ["Slussen"]
        assert nearby.stops[0].transport_modes == ["metro"]
        assert nearby.stops[0].distance_meters == 0
        live = await get_departures_near_location(
            59.32032,
            18.07245,
            radius_meters=400,
            transport_mode="metro",
            time_window_minutes=30,
        )
    finally:
        await http.aclose()
    assert live.sites[0].departures[0].destination == "Hagsätra"
    assert live.sites[0].error is None


@pytest.mark.asyncio
async def test_deviations_filters_and_journey_plan():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/stop-finder"):
            name = request.url.params["name_sf"]
            location = SLUSSEN if "Slussen" in name else TCENTRALEN
            return httpx.Response(200, json={"locations": [location]})
        if request.url.path.endswith("/lines"):
            return httpx.Response(
                200,
                json={"metro": [{"id": 19, "designation": "19", "transport_mode": "METRO"}]},
            )
        if request.url.path.endswith("/messages"):
            assert request.url.params.get_list("transport_mode") == ["METRO"]
            assert request.url.params.get_list("line") == ["19"]
            assert request.url.params.get_list("site") == ["9192"]
            return httpx.Response(
                200,
                json=[
                    {
                        "deviation_case_id": 5,
                        "priority": {"importance_level": 4},
                        "message_variants": [
                            {"header": "Hiss avstängd", "details": "Använd trappa.", "language": "sv"}
                        ],
                        "scope": {
                            "lines": [{"designation": "19", "transport_mode": "METRO"}],
                            "stop_areas": [{"name": "Slussen"}],
                        },
                    }
                ],
            )
        if request.url.path.endswith("/trips"):
            assert request.url.params["type_origin"] == "any"
            assert request.url.params["name_origin"] == "9091001000009192"
            assert request.url.params["name_destination"] == "9091001000009001"
            assert request.url.params["calc_number_of_trips"] == "1"
            assert request.url.params["incl_mot_2"] == "true"
            assert request.url.params["incl_mot_5"] == "false"
            return httpx.Response(
                200,
                json={
                    "journeys": [
                        {
                            "tripDuration": 180,
                            "interchanges": 0,
                            "legs": [
                                {
                                    "duration": 180,
                                    "origin": {
                                        "name": "Slussen, Stockholm",
                                        "type": "platform",
                                        "parent": {
                                            "type": "stop",
                                            "disassembledName": "Slussen",
                                            "name": "Slussen, Stockholm",
                                            "parent": {"type": "locality", "name": "Stockholm"},
                                        },
                                        "departureTimePlanned": "2026-12-18T08:00:00Z",
                                    },
                                    "destination": {
                                        "name": "T-Centralen, Stockholm",
                                        "type": "platform",
                                        "parent": {
                                            "type": "stop",
                                            "disassembledName": "T-Centralen",
                                            "name": "T-Centralen, Stockholm",
                                            "parent": {"type": "locality", "name": "Stockholm"},
                                        },
                                        "arrivalTimePlanned": "2026-12-18T08:03:00Z",
                                    },
                                    "transportation": {
                                        "disassembledName": "19",
                                        "product": {"class": 2, "name": "Metro"},
                                        "destination": {"name": "Hässelby strand"},
                                    },
                                }
                            ],
                        }
                    ]
                },
            )
        raise AssertionError(request.url.path)

    http = _install(handler)
    try:
        report = await get_deviations(transport_mode="metro", line="19", site="Slussen")
        plan = await plan_journey(
            "Slussen",
            "T-Centralen",
            transport_mode=["metro"],
            number_of_trips=1,
        )
        coordinate_plan_request = plan
    finally:
        await http.aclose()
    assert report.total == 1
    assert report.disruptions[0].header == "Hiss avstängd"
    assert report.disruptions[0].lines == ["19"]
    assert coordinate_plan_request.origin == "Slussen, Stockholm"
    assert coordinate_plan_request.journeys[0].legs[0].to_stop == "T-Centralen"


@pytest.mark.asyncio
async def test_coordinate_journey_and_api_errors():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/trips"):
            assert request.url.params["type_origin"] == "coord"
            assert request.url.params["name_origin"] == "18.072450:59.320320:WGS84[dd.ddddd]"
            assert request.url.params["itd_date"] == "20261218"
            assert request.url.params["itd_time"] == "0900"
            assert request.url.params["itd_trip_date_time_dep_arr"] == "dep"
            return httpx.Response(
                200,
                json={"systemMessages": [{"text": "origin: no matches"}], "journeys": []},
            )
        return httpx.Response(404, json={"message": "unknown site"})

    http = _install(handler)
    try:
        with pytest.raises(ToolError, match="no matches"):
            await plan_journey(
                "59.32032, 18.07245",
                "59.33138, 18.06043",
                when="2026-12-18T08:00:00Z",
            )
        with pytest.raises(ToolError, match="404"):
            await get_departures("9192")
        with pytest.raises(ToolError, match="coordinates"):
            await get_departures("59.32, 18.07")
        with pytest.raises(ToolError, match="integer"):
            await find_nearby_stops(59.32, 18.07, radius_meters=5)
        with pytest.raises(ToolError, match="arrive_by requires when"):
            await plan_journey("Slussen", "T-Centralen", arrive_by=True)
        with pytest.raises(ToolError, match="outside the Stockholm"):
            await plan_journey("51.5074, -0.1278", "T-Centralen")
        with pytest.raises(ToolError, match="taxi only"):
            await plan_journey("Slussen", "T-Centralen", transport_mode="taxi")
    finally:
        await http.aclose()


@pytest.mark.asyncio
async def test_ferry_filter_keeps_ship_departures():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/sites/9192/departures"
        assert request.url.params["transport"] == "FERRY"
        return httpx.Response(
            200,
            json={
                "departures": [
                    {
                        "destination": "Djurgården",
                        "state": "EXPECTED",
                        "scheduled": _soon(8),
                        "expected": _soon(8),
                        "line": {"designation": "80", "transport_mode": "SHIP"},
                        "stop_point": {"designation": "A"},
                        "deviations": [],
                    },
                    {
                        "destination": "Bus",
                        "state": "EXPECTED",
                        "scheduled": _soon(6),
                        "expected": _soon(6),
                        "line": {"designation": "57", "transport_mode": "BUS"},
                        "deviations": [],
                    },
                ],
                "stop_deviations": [],
            },
        )

    http = _install(handler)
    try:
        board = await get_departures("9192", transport_mode="ferry", forecast_minutes=30)
    finally:
        await http.aclose()
    assert [item.destination for item in board.departures] == ["Djurgården"]
    assert board.departures[0].transport_mode == "ship"


@pytest.mark.asyncio
async def test_ambiguous_stop_and_catalog_fallback():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/stop-finder"):
            if request.url.params["name_sf"] == "SLU":
                return httpx.Response(200, json={"locations": []})
            return httpx.Response(
                200,
                json={
                    "locations": [
                        {
                            "type": "stop",
                            "disassembledName": "Centralen",
                            "id": "9091001000001000",
                            "matchQuality": 800,
                        },
                        {
                            "type": "stop",
                            "disassembledName": "Centralen",
                            "id": "9091001000002000",
                            "matchQuality": 800,
                        },
                    ]
                },
            )
        if request.url.path == "/v1/sites":
            return httpx.Response(
                200,
                json=[
                    {
                        "id": 9192,
                        "gid": 9091001000009192,
                        "name": "Slussen",
                        "abbreviation": "SLU",
                        "lat": 59.32,
                        "lon": 18.07,
                    }
                ],
            )
        return httpx.Response(200, json={"departures": [], "stop_deviations": []})

    http = _install(handler)
    try:
        with pytest.raises(ToolError, match="Multiple stops"):
            await get_departures("Centralen")
        board = await get_departures("SLU", forecast_minutes=30)
    finally:
        await http.aclose()
    assert board.site_id == 9192
    assert board.message is not None
