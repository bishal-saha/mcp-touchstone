"""DEFECT: answers any method, even ones it does not have, with an empty result.

Expected: MCP-CONF-007. A client cannot tell "not supported" from "worked, nothing to say".
"""

from _kit import TOOLS, discover_result, modern, serve

serve(
    {
        "server/discover": lambda params: discover_result({"tools": {}}, "unknown-method-ok"),
        "tools/list": lambda params: modern({"tools": TOOLS}),
    },
    fallback=lambda params: modern({}, cacheable=False),  # the defect
)
