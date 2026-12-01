"""A small server built with the official MCP Python SDK (mcp 2.3.0): the real-world reference.

python sdk_server.py stdio
python sdk_server.py http <port>
"""

from __future__ import annotations

import sys

from mcp.server.mcpserver import MCPServer

server = MCPServer("touchstone-sdk-reference", version="1.0.0", instructions="Weather tools.")


@server.tool()
def get_weather(city: str) -> str:
    """Current weather for a city (fake)."""
    return f"Sunny in {city}"


@server.prompt()
def forecast_prompt(city: str) -> str:
    """Ask for a three-day forecast."""
    return f"Give a three-day forecast for {city}."


if __name__ == "__main__":
    if sys.argv[1:2] == ["http"]:
        server.run("streamable-http", host="127.0.0.1", port=int(sys.argv[2]))
    else:
        server.run()
