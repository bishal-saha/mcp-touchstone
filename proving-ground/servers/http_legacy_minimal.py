"""CLEAN (HTTP, legacy). A correct 2025-11-25 Streamable HTTP server with a session.

Expected: MCP-DEPR-001 only (info: speaks only the legacy protocol).
"""

from _kit import LEGACY, TOOLS, serve_http

serve_http(
    {
        "initialize": lambda params: {
            "protocolVersion": LEGACY,
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "http-legacy-minimal", "version": "1.0.0"},
        },
        "ping": lambda params: {},
        "tools/list": lambda params: {"tools": TOOLS},
    },
    legacy=True,
    session_id="legacy-session-1",
)
