"""DEFECT: a tool with no annotations at all, so no client can tell it only reads.

Expected: MCP-SCHM-006 (low).
"""

from _kit import TOOLS, discover_result, modern, serve

PLAIN = {k: v for k, v in TOOLS[0].items() if k != "annotations"}  # the defect

serve(
    {
        "server/discover": lambda params: discover_result({"tools": {}}, "no-annotations"),
        "tools/list": lambda params: modern({"tools": [PLAIN, TOOLS[1]]}),
    }
)
