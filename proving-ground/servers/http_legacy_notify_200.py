"""DEFECT (HTTP, legacy): answers the initialized notification with 200 instead of 202.

Expected: MCP-TRAN-008 (and MCP-DEPR-001, info).
"""

from _kit import LEGACY, TOOLS, serve_http

serve_http(
    {
        "initialize": lambda params: {
            "protocolVersion": LEGACY,
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "http-legacy-notify-200", "version": "1.0.0"},
        },
        "ping": lambda params: {},
        "tools/list": lambda params: {"tools": TOOLS},
    },
    legacy=True,
    notification_status=200,  # the defect
)
