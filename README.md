# Stockholm public transport MCP

MCP server for live SL traffic in Stockholm: stop search, nearby stops, departures, disruptions, and journey planning. The SL open APIs do not need an API key.

## Tools

- `search_stops` — find stops by name (site id, coordinates, modes)
- `find_nearby_stops` — sites near a latitude/longitude, closest first
- `get_departures` — live board for a stop name or site id (line, mode, destination, platform, scheduled and expected time, delay, cancellations, stop disruptions)
- `get_departures_near_location` — the same board for the closest stops around a coordinate
- `get_deviations` — current disruptions, filterable by mode, line, or stop
- `plan_journey` — trip options between stop names, site ids, or `latitude, longitude`

Coordinates are **latitude, longitude** (WGS84). Times are Europe/Stockholm. Site `9192` is Slussen and site `9001` is T-Centralen.

## Install and run

Requires [uv](https://docs.astral.sh/uv/).

```bash
uvx --from git+https://github.com/Leopaexd/stockholm-public-transport-mcp stockholm-public-transport-mcp
```

That starts the stdio server MCP clients expect. From a git clone:

```bash
uv run python server.py
```

Streamable HTTP (endpoint `http://127.0.0.1:8000/mcp`):

```bash
MCP_TRANSPORT=http MCP_PORT=8000 uvx --from git+https://github.com/Leopaexd/stockholm-public-transport-mcp stockholm-public-transport-mcp
```

`MCP_HOST` defaults to `127.0.0.1`. `MCP_PORT` defaults to `8000`. If `MCP_PORT` is unset, `PORT` is used. The server does not load `.env` files. Logs go to stderr.

## MCP client config

Stdio, for Cursor or Claude Desktop (`claude_desktop_config.json` uses the same `mcpServers` block):

```json
{
  "mcpServers": {
    "stockholm-public-transport": {
      "command": "uvx",
      "args": [
        "--from",
        "git+https://github.com/Leopaexd/stockholm-public-transport-mcp",
        "stockholm-public-transport-mcp"
      ]
    }
  }
}
```

Streamable HTTP, after starting the server with `MCP_TRANSPORT=http`:

```json
{
  "mcpServers": {
    "stockholm-public-transport": {
      "url": "http://127.0.0.1:8000/mcp"
    }
  }
}
```

Example arguments:

```json
{"query": "Slussen"}
```

```json
{"site": "9192", "transport_mode": "metro", "forecast_minutes": 30}
```

```json
{"origin": "Slussen", "destination": "T-Centralen"}
```

```json
{"lat": 59.3203, "lon": 18.0725, "radius_meters": 400}
```

The departures API returns the next board inside `forecast_minutes` (5–1200). It does not return a full-day timetable, and SL may cap how many rows it sends per line and direction.

## Development

```bash
uv sync --group dev
uv run pytest
uv run ruff check .
uvx --from . stockholm-public-transport-mcp
```

GitHub Actions runs the same lint and test commands, plus a short `uvx --from .` stdio smoke check.

## Data

Departure, disruption, and journey data is from Storstockholms Lokaltrafik (SL), published through Trafiklab without an API key:

- [SL Transport](https://www.trafiklab.se/api/other-apis/sl/transport/) — `https://transport.integration.sl.se/v1`
- [SL Deviations](https://www.trafiklab.se/api/other-apis/sl/deviations/) — `https://deviations.integration.sl.se/v1`
- [SL Journey Planner v2](https://www.trafiklab.se/api/other-apis/sl/journey-planner-2/) — `https://journeyplanner.integration.sl.se/v2`

Nearby search uses site coordinates from the Transport API. The older nearby-stops API was shut down on 30 June 2025. Please keep traffic light; the deviations API asks for about one request a minute (this server caches those responses for 45 seconds). This project is not affiliated with SL or Trafiklab.

## License

MIT. See [LICENSE](LICENSE).

This README was written with the help of an AI assistant.
