"""Compatibility entry point so `uv run python server.py` starts the server."""

from stockholm_public_transport_mcp.server import main

if __name__ == "__main__":
    main()
