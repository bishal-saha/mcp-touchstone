"""DEFECT: a legacy server whose initialize result has no serverInfo. Expected: MCP-CONF-005
(and MCP-DEPR-001, info: it speaks only the legacy protocol)."""

from _kit import LEGACY, TOOLS, serve

serve(
    {
        "initialize": lambda params: {  # the defect: serverInfo is missing
            "protocolVersion": LEGACY,
            "capabilities": {"tools": {}},
        },
        "ping": lambda params: {},
        "tools/list": lambda params: {"tools": TOOLS},
    },
    check_modern=False,
)
