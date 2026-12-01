"""DEFECT: the server/discover result lacks resultType and ttlMs.

Expected: MCP-CONF-001 (discover shape) and MCP-CONF-003 (every result needs resultType).

Typical of a server ported from 2025-11-25 by hand: the new required result fields are missing.
"""

from _kit import MODERN, TOOLS, modern, serve

serve(
    {
        "server/discover": lambda params: {  # the defect: no resultType, no ttlMs
            "supportedVersions": [MODERN],
            "capabilities": {"tools": {}},
            "cacheScope": "public",
        },
        "tools/list": lambda params: modern({"tools": TOOLS}),
    }
)
