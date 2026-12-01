"""DEFECT: unknown methods are answered with the server's own file path. Expected: MCP-SEC-005
(low)."""

from _kit import TOOLS, RpcError, call_tool, discover_result, modern, serve


def unknown(params: dict) -> dict:
    raise RpcError(-32601, "Method not found: no handler in /home/deploy/weather/server/routes.py")


serve(
    {
        "server/discover": lambda params: discover_result({"tools": {}}, "leaks-paths"),
        "tools/list": lambda params: modern({"tools": TOOLS}),
        "tools/call": call_tool,
    },
    fallback=unknown,
)
