"""CLEAN. Declares tools.listChanged and acknowledges subscriptions/listen correctly (first message,
right subscription id), then keeps the subscription open until it is cancelled.

Expected: no findings.
"""

import _kit
from _kit import TOOLS, NoReply, call_tool, discover_result, modern, serve, write

SUBSCRIPTION_ID = "io.modelcontextprotocol/subscriptionId"


def listen(params: dict) -> dict:
    agreed = {
        k: v for k, v in (params.get("notifications") or {}).items() if k == "toolsListChanged"
    }
    write(
        {
            "jsonrpc": "2.0",
            "method": "notifications/subscriptions/acknowledged",
            "params": {"_meta": {SUBSCRIPTION_ID: _kit.CURRENT_ID}, "notifications": agreed},
        }
    )
    raise NoReply  # the subscription stays open; no response until it ends


serve(
    {
        "server/discover": lambda params: discover_result(
            {"tools": {"listChanged": True}}, "listen-ok"
        ),
        "tools/list": lambda params: modern({"tools": TOOLS}),
        "tools/call": call_tool,
        "subscriptions/listen": listen,
    }
)
