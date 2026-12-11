"""DEFECT: 45 tools, one per city, instead of one tool with a city parameter.

Expected: MCP-SCHM-010.

The endpoint-per-entity shape the author's tool-shape benchmark measured against.
"""

from _kit import discover_result, modern, serve

CITIES = [f"city{i:02d}" for i in range(45)]
TOOLS = [
    {
        "name": f"weather_{city}",
        "description": f"Current weather in {city}.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
        "annotations": {"readOnlyHint": True},
    }
    for city in CITIES
]

serve(
    {
        "server/discover": lambda params: discover_result({"tools": {}}, "too-many-tools"),
        "tools/list": lambda params: modern({"tools": TOOLS}),
    }
)
