"""DEFECT: a legacy server that does not answer ping. Expected: MCP-CONF-006
(and MCP-DEPR-001, info). Gateways use ping as a health check; this server looks dead."""

from _kit import LEGACY, TOOLS, serve

serve(
    {
        "initialize": lambda params: {
            "protocolVersion": LEGACY,
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "legacy-no-ping", "version": "1.0.0"},
        },
        # the defect: no "ping" handler, so ping gets -32601
        "tools/list": lambda params: {"tools": TOOLS},
    },
    check_modern=False,
)
