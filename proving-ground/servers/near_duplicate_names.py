"""DEFECT: get_weather and getWeather side by side (two modules, two naming styles).

Expected: MCP-SCHM-011.
"""

from _kit import TOOLS, discover_result, modern, serve

TWIN = {**TOOLS[0], "name": "getWeather", "description": "Weather right now for a city."}

serve(
    {
        "server/discover": lambda params: discover_result({"tools": {}}, "near-duplicate-names"),
        "tools/list": lambda params: modern({"tools": [*TOOLS, TWIN]}),
    }
)
