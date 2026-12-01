"""DEFECT: "city or coordinates" modelled with typed properties inside oneOf branches.

Expected: MCP-SCHM-007. The spec's guidance: properties at the root, branches only say which are
required.
"""

from _kit import TOOLS, discover_result, modern, serve

LOOKUP = {
    "name": "lookup_weather",
    "description": "Weather by city name or by coordinates.",
    "inputSchema": {
        "type": "object",
        "oneOf": [  # the defect: types inside the branches
            {"properties": {"city": {"type": "string"}}, "required": ["city"]},
            {
                "properties": {"lat": {"type": "number"}, "lon": {"type": "number"}},
                "required": ["lat", "lon"],
            },
        ],
    },
    "annotations": {"readOnlyHint": True},
}

serve(
    {
        "server/discover": lambda params: discover_result({"tools": {}}, "typed-oneof"),
        "tools/list": lambda params: modern({"tools": [*TOOLS, LOOKUP]}),
    }
)
