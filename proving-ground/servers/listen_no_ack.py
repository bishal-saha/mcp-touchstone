"""DEFECT: declares tools.listChanged but never acknowledges subscriptions/listen.

Expected: MCP-FAIL-004. The client cannot tell whether the stream is live.
"""

from _kit import TOOLS, NoReply, call_tool, discover_result, modern, serve


def listen(params: dict) -> dict:
    raise NoReply  # the defect: no notifications/subscriptions/acknowledged


serve(
    {
        "server/discover": lambda params: discover_result(
            {"tools": {"listChanged": True}}, "listen-no-ack"
        ),
        "tools/list": lambda params: modern({"tools": TOOLS}),
        "tools/call": call_tool,
        "subscriptions/listen": listen,
    }
)
