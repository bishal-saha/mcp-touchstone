"""DEFECT: a tool whose inputSchema root is an array, not an object. Expected: MCP-SCHM-001.

Tool arguments are always a JSON object; the 2026-07-28 schema requires type "object" at the root.
"""

from _kit import TOOLS, discover_result, modern, serve

BAD = {
    "name": "set_cities",
    "description": "Replace the list of cities the weather source watches.",
    "inputSchema": {"type": "array", "items": {"type": "string"}},  # the defect
    "annotations": {"readOnlyHint": False, "destructiveHint": True},
}

serve(
    {
        "server/discover": lambda params: discover_result({"tools": {}}, "schema-not-object"),
        "tools/list": lambda params: modern({"tools": [*TOOLS, BAD]}),
    }
)
