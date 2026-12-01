"""DEFECT: one tool has no name, another has "inputSchema": null. Expected: MCP-CONF-009."""

from _kit import TOOLS, discover_result, modern, serve

BROKEN = [
    TOOLS[0],
    {"description": "A tool without a name.", "inputSchema": {"type": "object"}},  # the defect
    {
        "name": "no_schema",
        "description": "A tool whose input schema is null.",
        "inputSchema": None,
    },  # the defect
]

serve(
    {
        "server/discover": lambda params: discover_result({"tools": {}}, "bad-tool-shape"),
        "tools/list": lambda params: modern({"tools": BROKEN}),
    }
)
