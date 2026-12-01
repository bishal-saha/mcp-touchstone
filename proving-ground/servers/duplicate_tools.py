"""DEFECT: two tools share the name get_weather. Expected: MCP-CONF-010.

A client calling "get_weather" cannot know which one it gets; typical after merging two modules.
"""

from _kit import TOOLS, discover_result, modern, serve

DUPLICATED = [*TOOLS, {**TOOLS[0], "description": "Weather, second copy."}]  # the defect

serve(
    {
        "server/discover": lambda params: discover_result({"tools": {}}, "duplicate-tools"),
        "tools/list": lambda params: modern({"tools": DUPLICATED}),
    }
)
