"""DEFECT (HTTP): answers GET on the MCP endpoint with 200 instead of 405. Expected: MCP-TRAN-006.

2026-07-28 removed the GET stream; old clients that still open it must get 405 so they fall back.
"""

from _kit import TOOLS, discover_result, modern, serve_http

serve_http(
    {
        "server/discover": lambda params: discover_result({"tools": {}}, "http-get-200"),
        "tools/list": lambda params: modern({"tools": TOOLS}),
    },
    get_status=200,  # the defect
)
