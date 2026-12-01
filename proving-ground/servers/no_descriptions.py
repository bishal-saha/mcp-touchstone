"""DEFECT: a tool with no description, and a required parameter with none either.

Expected: MCP-SCHM-008. The model must guess what "fetch" does and what "q" means.
"""

from _kit import TOOLS, discover_result, modern, serve

BARE = {
    "name": "fetch",  # the defect: no description
    "inputSchema": {
        "type": "object",
        "properties": {"q": {"type": "string"}},  # the defect: no description
        "required": ["q"],
    },
    "annotations": {"readOnlyHint": True},
}

serve(
    {
        "server/discover": lambda params: discover_result({"tools": {}}, "no-descriptions"),
        "tools/list": lambda params: modern({"tools": [*TOOLS, BARE]}),
    }
)
