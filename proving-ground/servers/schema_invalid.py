"""DEFECT: a tool schema that is not valid JSON Schema ("minimum": "zero"). Expected: MCP-SCHM-002.

Clients must validate schemas in their dialect; an invalid one is rejected or half-applied.
"""

from _kit import TOOLS, discover_result, modern, serve

BAD = {
    "name": "get_forecast",
    "description": "Forecast for one city over the next few days.",
    "inputSchema": {
        "type": "object",
        "properties": {
            "city": {"type": "string", "description": "City name"},
            "days": {"type": "integer", "minimum": "zero", "description": "Days ahead"},  # defect
        },
        "required": ["city"],
    },
    "annotations": {"readOnlyHint": True},
}

serve(
    {
        "server/discover": lambda params: discover_result({"tools": {}}, "schema-invalid"),
        "tools/list": lambda params: modern({"tools": [*TOOLS, BAD]}),
    }
)
