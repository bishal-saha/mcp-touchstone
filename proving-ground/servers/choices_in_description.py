"""DEFECT: a parameter lists its allowed values in prose, not as an enum. Expected: MCP-SCHM-012."""

from _kit import TOOLS, discover_result, modern, serve

TEMPERATURE = {
    "name": "get_temperature",
    "description": "Current temperature for one city.",
    "inputSchema": {
        "type": "object",
        "properties": {
            "city": {"type": "string", "description": "City name"},
            "unit": {
                "type": "string",
                "description": "Either 'celsius' or 'fahrenheit'.",  # the defect: no enum
            },
        },
        "required": ["city"],
    },
    "annotations": {"readOnlyHint": True},
}

serve(
    {
        "server/discover": lambda params: discover_result({"tools": {}}, "choices-in-description"),
        "tools/list": lambda params: modern({"tools": [*TOOLS, TEMPERATURE]}),
    }
)
