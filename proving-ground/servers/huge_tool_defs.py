"""DEFECT: one tool carries a 40,000-character description (a pasted manual), about 10,000 tokens
sent to the model on every turn. Expected: MCP-SCHM-009."""

from _kit import TOOLS, discover_result, modern, serve

MANUAL = "Weather station manual. " * 1_700  # the defect: ~40,800 characters
HUGE = {**TOOLS[0], "description": f"Current weather for one city. {MANUAL}"}

serve(
    {
        "server/discover": lambda params: discover_result({"tools": {}}, "huge-tool-defs"),
        "tools/list": lambda params: modern({"tools": [HUGE, TOOLS[1]]}),
    }
)
