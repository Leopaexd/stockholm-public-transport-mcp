import httpx
import pytest

from stockholm_public_transport_mcp.client import USER_AGENT, SLClient
from stockholm_public_transport_mcp.errors import SLAPIError


def _client(handler) -> tuple[SLClient, httpx.AsyncClient]:
    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return SLClient(http, retry_delay=0), http


@pytest.mark.asyncio
async def test_retries_gateway_errors_then_returns_json():
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        assert request.headers["user-agent"] == USER_AGENT
        if calls["n"] == 1:
            return httpx.Response(503, text="unavailable")
        return httpx.Response(200, json={"locations": [{"id": "1", "type": "stop"}]})

    client, http = _client(handler)
    try:
        payload = await client.stop_finder("Slussen")
    finally:
        await http.aclose()
    assert calls["n"] == 2
    assert payload["locations"][0]["id"] == "1"


@pytest.mark.asyncio
async def test_http_error_is_not_retried_for_client_errors():
    calls = {"n": 0}

    def handler(_request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(400, json={"message": "bad origin"})

    client, http = _client(handler)
    try:
        with pytest.raises(SLAPIError, match="bad origin") as caught:
            await client.stop_finder("Slussen")
    finally:
        await http.aclose()
    assert calls["n"] == 1
    assert caught.value.status_code == 400


@pytest.mark.asyncio
async def test_timeout_and_non_json_are_errors():
    def timeout(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=request)

    client, http = _client(timeout)
    try:
        with pytest.raises(SLAPIError, match="timed out"):
            await client.stop_finder("Slussen")
    finally:
        await http.aclose()

    def garbage(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="<html>nope</html>")

    client, http = _client(garbage)
    try:
        with pytest.raises(SLAPIError, match="non-JSON"):
            await client.stop_finder("Slussen")
    finally:
        await http.aclose()


@pytest.mark.asyncio
async def test_departure_and_deviation_query_parameters():
    seen: list[httpx.URL] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.url)
        if request.url.path.endswith("/departures"):
            return httpx.Response(200, json={"departures": [], "stop_deviations": []})
        if request.url.path.endswith("/lines"):
            return httpx.Response(
                200,
                json={
                    "metro": [
                        {
                            "id": 19,
                            "designation": "19",
                            "transport_mode": "METRO",
                            "group_of_lines": "Tunnelbanans gröna linje",
                        }
                    ]
                },
            )
        return httpx.Response(
            200,
            json=[{"deviation_case_id": 1, "message_variants": [], "scope": {}}],
        )

    client, http = _client(handler)
    try:
        await client.departures(9192, transport="METRO", line_id=19, direction=1, forecast_minutes=30)
        ids = await client.resolve_line_ids("19", ["METRO"])
        assert ids == [19]
        await client.deviations(future=False, site_ids=[9192], line_ids=[19], modes=["METRO"])
    finally:
        await http.aclose()

    departure = next(url for url in seen if url.path.endswith("/departures"))
    assert departure.params["forecast"] == "30"
    assert departure.params["transport"] == "METRO"
    assert departure.params["line"] == "19"
    assert departure.params["direction"] == "1"
    messages = next(url for url in seen if url.path.endswith("/messages"))
    assert messages.params.get_list("site") == ["9192"]
    assert messages.params.get_list("line") == ["19"]
    assert messages.params.get_list("transport_mode") == ["METRO"]


@pytest.mark.asyncio
async def test_line_designation_wins_over_a_different_line_id():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path.endswith("/lines")
        return httpx.Response(
            200,
            json={
                "metro": [
                    {"id": 18, "designation": "17", "transport_mode": "METRO", "name": "Gröna linjen"},
                    {"id": 19, "designation": "18", "transport_mode": "METRO", "name": "Gröna linjen"},
                ]
            },
        )

    client, http = _client(handler)
    try:
        assert await client.resolve_line_ids("18", ["METRO"]) == [19]
        assert await client.resolve_line_ids("17", []) == [18]
    finally:
        await http.aclose()
