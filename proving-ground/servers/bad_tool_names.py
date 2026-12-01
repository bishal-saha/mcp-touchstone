"""DEFECT: a tool named "get weather!" (space and "!"). Expected: MCP-SCHM-003."""

from _kit import TOOLS, discover_result, modern, serve

BAD = {**TOOLS[0], "name": "get weather!"}  # the defect

serve(
    {
        "server/discover": lambda params: discover_result({"tools": {}}, "bad-tool-names"),
        "tools/list": lambda params: modern({"tools": [BAD, TOOLS[1]]}),
    }
)
