"""DEPRECATED FEATURE: a modern server that declares the logging capability.

Expected: MCP-DEPR-002 (info only; logging over MCP is deprecated since 2026-07-28).
"""

from _kit import TOOLS, discover_result, modern, serve

serve(
    {
        "server/discover": lambda params: discover_result(
            {"tools": {}, "logging": {}}, "logging-cap"
        ),
        "tools/list": lambda params: modern({"tools": TOOLS}),
    }
)
