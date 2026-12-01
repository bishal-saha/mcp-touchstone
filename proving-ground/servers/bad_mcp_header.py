"""DEFECT: x-mcp-header values that break the spec: a space in the name, and one inside "items".

Expected: MCP-SCHM-004. Clients on Streamable HTTP must drop this tool entirely.
"""

from _kit import TOOLS, discover_result, modern, serve

ROUTED = {
    "name": "get_regional_weather",
    "description": "Current weather for several cities in one region.",
    "inputSchema": {
        "type": "object",
        "properties": {
            "region": {
                "type": "string",
                "description": "Region code",
                "x-mcp-header": "Region Name",  # the defect: a space is not allowed
            },
            "cities": {
                "type": "array",
                "description": "Cities in the region",
                "items": {"type": "string", "x-mcp-header": "City"},  # the defect: inside items
            },
        },
        "required": ["region"],
    },
    "annotations": {"readOnlyHint": True},
}

serve(
    {
        "server/discover": lambda params: discover_result({"tools": {}}, "bad-mcp-header"),
        "tools/list": lambda params: modern({"tools": [*TOOLS, ROUTED]}),
    }
)
