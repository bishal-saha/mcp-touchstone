"""DEFECT (HTTP): a 2026-07-28 server that hands out Mcp-Session-Id headers. Expected: MCP-TRAN-007.

2026-07-28 removed sessions; a modern server must not mint or echo session ids.
"""

from _kit import TOOLS, discover_result, modern, serve_http

serve_http(
    {
        "server/discover": lambda params: discover_result({"tools": {}}, "http-mints-session"),
        "tools/list": lambda params: modern({"tools": TOOLS}),
    },
    session_id="a1b2c3",  # the defect
)
