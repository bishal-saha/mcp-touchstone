"""DEFECT: ignores an invalid cursor and returns the first page again. Expected: MCP-CONF-012.

A client following a stale cursor silently gets duplicates instead of an error it can act on.
"""

from _kit import TOOLS, discover_result, modern, serve

serve(
    {
        "server/discover": lambda params: discover_result({"tools": {}}, "cursor-ignored"),
        "tools/list": lambda params: modern({"tools": TOOLS}),
    },
    accept_cursors=True,  # the defect: any cursor is "fine"
)
