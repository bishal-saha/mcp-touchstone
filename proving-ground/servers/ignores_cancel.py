"""DEFECT: a slow read-only tool that keeps working and answers after being cancelled.

Expected: MCP-FAIL-001. The server reads one message at a time, so it only sees the cancel after
it has already sent the result.
"""

import time

from _kit import RpcError, discover_result, modern, serve, tool_result

SLOW = {
    "name": "build_report",
    "description": "Build a weather report for one city (takes a couple of seconds).",
    "inputSchema": {
        "type": "object",
        "properties": {"city": {"type": "string", "description": "City name"}},
        "required": ["city"],
    },
    "annotations": {"readOnlyHint": True},
}


def call(params: dict) -> dict:
    arguments = params.get("arguments")
    if not isinstance(arguments, dict):
        raise RpcError(-32602, "arguments must be an object")
    city = arguments.get("city")
    if not isinstance(city, str) or not city:
        return tool_result("city must be a non-empty string", error=True)
    time.sleep(1.5)  # the defect: no way to notice a cancel while working
    return tool_result(f"Report for {city[:40]}")


serve(
    {
        "server/discover": lambda params: discover_result({"tools": {}}, "ignores-cancel"),
        "tools/list": lambda params: modern({"tools": [SLOW]}),
        "tools/call": call,
    }
)
