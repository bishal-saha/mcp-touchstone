"""CLEAN. A slow read-only tool that stops when it is cancelled: requests run in a worker thread,
the main thread keeps reading and marks cancelled ids. Expected: no findings."""

import json
import sys
import threading
import time

from _kit import RpcError, answer, discover_result, modern, tool_result, write

SLOW = {
    "name": "build_report",
    "description": "Build a weather report for one city (takes a couple of seconds).",
    "inputSchema": {
        "type": "object",
        "properties": {"city": {"type": "string", "description": "City name"}},
        "required": ["city"],
    },
    "annotations": {"readOnlyHint": True},
}
cancelled: set = set()
lock = threading.Lock()


def call(params: dict) -> dict:
    arguments = params.get("arguments")
    if not isinstance(arguments, dict):
        raise RpcError(-32602, "arguments must be an object")
    city = arguments.get("city")
    if not isinstance(city, str) or not city:
        return tool_result("city must be a non-empty string", error=True)
    time.sleep(1.5)
    return tool_result(f"Report for {city[:40]}")


HANDLERS = {
    "server/discover": lambda params: discover_result({"tools": {}}, "honours-cancel"),
    "tools/list": lambda params: modern({"tools": [SLOW]}),
    "tools/call": call,
}


def work(message: dict) -> None:
    response = answer(message, HANDLERS)
    with lock:
        if response is not None and message.get("id") not in cancelled:
            write(response)


for line in sys.stdin:
    try:
        message = json.loads(line)
    except ValueError:
        write({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}})
        continue
    if isinstance(message, dict) and message.get("method") == "notifications/cancelled":
        with lock:
            cancelled.add((message.get("params") or {}).get("requestId"))
        continue
    threading.Thread(target=work, args=(message,), daemon=True).start()
