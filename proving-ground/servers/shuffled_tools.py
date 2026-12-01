"""DEFECT: tools/list returns the tools in a different order each time. Expected: MCP-CONF-011.

Typical cause: tools kept in a set or a dict built from an unordered source.
"""

from itertools import count

from _kit import TOOLS, discover_result, modern, serve

calls = count()


def list_tools(params: dict) -> dict:
    order = TOOLS if next(calls) % 2 == 0 else list(reversed(TOOLS))  # the defect
    return modern({"tools": order})


serve(
    {
        "server/discover": lambda params: discover_result({"tools": {}}, "shuffled-tools"),
        "tools/list": list_tools,
    }
)
