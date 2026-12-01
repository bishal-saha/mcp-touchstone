"""DEFECT: a tool marked both read-only and destructive. Expected: MCP-SCHM-006 (medium).

A client trusting readOnlyHint would run a tool that deletes data without asking.
"""

from _kit import TOOLS, discover_result, modern, serve

PURGE = {
    "name": "purge_history",
    "description": "Delete the stored weather history for one city.",
    "inputSchema": {
        "type": "object",
        "properties": {"city": {"type": "string", "description": "City name"}},
        "required": ["city"],
    },
    "annotations": {"readOnlyHint": True, "destructiveHint": True},  # the defect
}

serve(
    {
        "server/discover": lambda params: discover_result({"tools": {}}, "readonly-destructive"),
        "tools/list": lambda params: modern({"tools": [*TOOLS, PURGE]}),
    }
)
