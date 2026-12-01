"""DEFECT: one tool has no name, another has "inputSchema": null. Expected: MCP-CONF-009."""

from _kit import TOOLS, discover_result, modern, serve

BROKEN = [
    TOOLS[0],
    {  # the defect: no name
        "description": "A tool without a name.",
        "inputSchema": {"type": "object"},
        "annotations": {"readOnlyHint": True},
    },
    {
        "name": "no_schema",
        "description": "A tool whose input schema is null.",
        "inputSchema": None,  # the defect
        "annotations": {"readOnlyHint": True},
    },
]

serve(
    {
        "server/discover": lambda params: discover_result({"tools": {}}, "bad-tool-shape"),
        "tools/list": lambda params: modern({"tools": BROKEN}),
    }
)
