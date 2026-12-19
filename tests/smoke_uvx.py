"""Start the packaged server with uvx and list its tools over stdio."""

import asyncio
import os
import sys

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

EXPECTED_TOOLS = {
    "search_stops",
    "find_nearby_stops",
    "get_departures",
    "get_departures_near_location",
    "get_deviations",
    "plan_journey",
}


async def main() -> None:
    params = StdioServerParameters(
        command="uvx",
        args=["--from", ".", "stockholm-public-transport-mcp"],
        env={**os.environ, "PATH": os.environ.get("PATH", "")},
    )
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            listed = await session.list_tools()
    names = {tool.name for tool in listed.tools}
    if names != EXPECTED_TOOLS:
        raise SystemExit(f"Unexpected tools from uvx: {sorted(names)}")
    print("uvx smoke ok:", ", ".join(sorted(names)))


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except Exception as exc:
        print(exc, file=sys.stderr)
        raise
