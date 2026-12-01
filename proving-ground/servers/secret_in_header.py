"""DEFECT: an API key mirrored into an HTTP header that every proxy can log.

Expected: MCP-SCHM-005.
"""

from _kit import TOOLS, discover_result, modern, serve

PARTNER = {
    "name": "partner_forecast",
    "description": "Forecast from a partner service, using the caller's partner key.",
    "inputSchema": {
        "type": "object",
        "properties": {
            "city": {"type": "string", "description": "City name", "x-mcp-header": "City"},
            "api_key": {
                "type": "string",
                "description": "Partner API key",
                "x-mcp-header": "Partner-Key",  # the defect
            },
        },
        "required": ["city", "api_key"],
    },
    "annotations": {"readOnlyHint": True},
}

serve(
    {
        "server/discover": lambda params: discover_result({"tools": {}}, "secret-in-header"),
        "tools/list": lambda params: modern({"tools": [*TOOLS, PARTNER]}),
    }
)
