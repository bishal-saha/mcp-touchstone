"""DEFECT: "required" names a parameter that is not in "properties" (renamed from "city" to
"location", the required list was not updated). Expected: MCP-SCHM-013."""

from _kit import TOOLS, discover_result, modern, serve

BAD = {
    "name": "get_humidity",
    "description": "Current relative humidity for one location.",
    "inputSchema": {
        "type": "object",
        "properties": {"location": {"type": "string", "description": "City or postcode"}},
        "required": ["city"],  # the defect
        "additionalProperties": False,
    },
    "annotations": {"readOnlyHint": True},
}

serve(
    {
        "server/discover": lambda params: discover_result({"tools": {}}, "required-not-declared"),
        "tools/list": lambda params: modern({"tools": [*TOOLS, BAD]}),
    }
)
