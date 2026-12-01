"""DEFECT: list results have no resultType. Expected: MCP-CONF-003.

A server ported from 2025-11-25 that added server/discover but forgot that every 2026-07-28 result
now says whether it is final ("complete") or asks for input ("input_required").
"""

from _kit import TOOLS, discover_result, serve

serve(
    {
        "server/discover": lambda params: discover_result({"tools": {}}, "no-result-type"),
        # the defect: cache hints are there, resultType is not
        "tools/list": lambda params: {"tools": TOOLS, "ttlMs": 0, "cacheScope": "public"},
    }
)
