"""DEFECT: a tool that crashes the whole server when "city" is missing (no input validation).

Expected: MCP-ROB-002 (high: the server crashed).
"""

from _kit import TOOLS, discover_result, modern, serve, tool_result


def call(params: dict) -> dict:
    city = params["arguments"]["city"]  # the defect: KeyError ends the process
    return tool_result(f"Sunny in {city}")


serve(
    {
        "server/discover": lambda params: discover_result(
            {"tools": {}}, "crashes-on-missing-field"
        ),
        "tools/list": lambda params: modern({"tools": TOOLS[:1]}),
        "tools/call": call,
    }
)
