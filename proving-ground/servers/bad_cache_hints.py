"""DEFECT: tools/list has a negative ttlMs and an unknown cacheScope. Expected: MCP-CONF-004.

cacheScope decides whether a shared cache may give one user's tool list to another user.
"""

from _kit import TOOLS, discover_result, serve

serve(
    {
        "server/discover": lambda params: discover_result({"tools": {}}, "bad-cache-hints"),
        "tools/list": lambda params: {
            "tools": TOOLS,
            "resultType": "complete",
            "ttlMs": -1,  # the defect
            "cacheScope": "shared",  # the defect
        },
    }
)
