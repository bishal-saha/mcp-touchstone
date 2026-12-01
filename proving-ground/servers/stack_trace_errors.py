"""DEFECT: bad input is answered with the Python traceback. Expected: MCP-ROB-002 (stack trace).

The traceback tells an attacker the language, the file layout and the code path, and tells the
model nothing it can fix.
"""

import traceback

from _kit import TOOLS, discover_result, modern, serve, tool_result


def call(params: dict) -> dict:
    try:
        city = params["arguments"]["city"].strip()
        return tool_result(f"Sunny in {city}")
    except Exception:
        return tool_result(traceback.format_exc(), error=True)  # the defect


serve(
    {
        "server/discover": lambda params: discover_result({"tools": {}}, "stack-trace-errors"),
        "tools/list": lambda params: modern({"tools": TOOLS[:1]}),
        "tools/call": call,
    }
)
