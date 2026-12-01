"""CLEAN. A correct 2026-07-28 server with two read-only tools. Expected: no findings."""

from _kit import TOOLS, discover_result, modern, serve

serve(
    {
        "server/discover": lambda params: discover_result({"tools": {}}, "modern-minimal"),
        "tools/list": lambda params: modern({"tools": TOOLS}),
    }
)
