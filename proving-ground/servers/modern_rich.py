"""CLEAN. A correct 2026-07-28 server that uses the less common features correctly: tools/list over
two pages with a real cursor, positive ttlMs, cacheScope "private". Expected: no findings.

It exists to catch false positives that the minimal servers cannot show.
"""

from _kit import (
    PROMPTS,
    RESOURCES,
    TOOLS,
    RpcError,
    call_tool,
    discover_result,
    get_prompt,
    read_resource,
    serve,
)

EXTRA = {
    "name": "get_alerts",
    "description": "Weather alerts for one city.",
    "inputSchema": {
        "type": "object",
        "properties": {"city": {"type": "string", "description": "City name, e.g. Pune"}},
        "required": ["city"],
        "additionalProperties": False,
    },
    "annotations": {"readOnlyHint": True},
}


def private(result: dict) -> dict:
    return {**result, "resultType": "complete", "ttlMs": 60_000, "cacheScope": "private"}


def list_tools(params: dict) -> dict:
    cursor = params.get("cursor")
    if cursor is None:
        return private({"tools": TOOLS, "nextCursor": "page-2"})
    if cursor == "page-2":
        return private({"tools": [EXTRA]})
    raise RpcError(-32602, "Invalid cursor")


serve(
    {
        "server/discover": lambda params: discover_result(
            {"tools": {}, "resources": {}, "prompts": {}}, "modern-rich"
        ),
        "tools/list": list_tools,
        "tools/call": call_tool,
        "resources/list": lambda params: private({"resources": RESOURCES}),
        "resources/templates/list": lambda params: private({"resourceTemplates": []}),
        "resources/read": read_resource,
        "prompts/list": lambda params: private({"prompts": PROMPTS}),
        "prompts/get": get_prompt,
    },
    accept_cursors=True,  # list_tools validates its own cursors
)
