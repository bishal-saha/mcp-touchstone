"""A scripted stdio MCP server for unit tests. Standard library only.

Flags change its behaviour so tests can provoke one problem at a time:

  --noise             print a non-JSON line to stdout before anything else
  --silent-on METHOD  never answer METHOD (repeatable)
  --exit-on METHOD    exit at once when METHOD arrives
  --ignore-eof        keep running after stdin closes, and ignore SIGTERM
  --server-request    send a request to the client before the first reply
  --stray             send a response with an id the client never used
  --stderr-bytes N    write N bytes to stderr at start
  --legacy            behave like a 2025-11-25 server (no server/discover)
"""

from __future__ import annotations

import argparse
import json
import signal
import sys
import time
from typing import Any

MODERN = "2026-07-28"
LEGACY = "2025-11-25"
TOOLS = [
    {
        "name": "get_weather",
        "description": "Current weather for a city.\nUses a fake source.",
        "inputSchema": {"type": "object", "properties": {"city": {"type": "string"}}},
        "annotations": {"readOnlyHint": True},
    }
]


def send(message: dict[str, Any]) -> None:
    sys.stdout.write(json.dumps(message) + "\n")
    sys.stdout.flush()


def reply(msg_id: Any, result: dict[str, Any]) -> None:
    send({"jsonrpc": "2.0", "id": msg_id, "result": result})


def error(msg_id: Any, code: int, message: str) -> None:
    send({"jsonrpc": "2.0", "id": msg_id, "error": {"code": code, "message": message}})


def handle(msg: dict[str, Any], args: argparse.Namespace) -> None:
    method = msg.get("method")
    msg_id = msg.get("id")
    if method is None:  # a response from the client to our server request
        send({"jsonrpc": "2.0", "method": "test/got-response", "params": msg})
        return
    if method in args.exit_on:
        sys.exit(3)
    if msg_id is None or method in args.silent_on:
        return  # notifications get no reply
    if method == "server/discover":
        if args.legacy:
            error(msg_id, -32601, "Method not found")
            return
        reply(
            msg_id,
            {
                "resultType": "complete",
                "ttlMs": 0,
                "cacheScope": "public",
                "supportedVersions": [MODERN],
                "capabilities": {"tools": {}},
                "_meta": {"io.modelcontextprotocol/serverInfo": {"name": "echo", "version": "1"}},
            },
        )
    elif method == "initialize":
        reply(
            msg_id,
            {
                "protocolVersion": LEGACY,
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "echo", "version": "1"},
            },
        )
    elif method == "tools/list":
        result: dict[str, Any] = {"tools": TOOLS}
        if not args.legacy:
            result |= {"resultType": "complete", "ttlMs": 0, "cacheScope": "public"}
        reply(msg_id, result)
    else:
        reply(msg_id, {"echo": {"method": method, "params": msg.get("params")}})


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--noise", action="store_true")
    parser.add_argument("--silent-on", action="append", default=[])
    parser.add_argument("--exit-on", action="append", default=[])
    parser.add_argument("--ignore-eof", action="store_true")
    parser.add_argument("--server-request", action="store_true")
    parser.add_argument("--stray", action="store_true")
    parser.add_argument("--stderr-bytes", type=int, default=0)
    parser.add_argument("--legacy", action="store_true")
    args = parser.parse_args()

    if args.ignore_eof:
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
    if args.stderr_bytes:
        sys.stderr.write("e" * args.stderr_bytes)
        sys.stderr.flush()
    if args.noise:
        print("echo server starting up", flush=True)

    first = True
    for line in sys.stdin:
        msg = json.loads(line)
        if first and msg.get("id") is not None:
            first = False
            if args.server_request:
                send({"jsonrpc": "2.0", "id": "srv-1", "method": "roots/list"})
            if args.stray:
                send({"jsonrpc": "2.0", "id": 999, "result": {}})
        handle(msg, args)

    if args.ignore_eof:
        while True:
            time.sleep(1)


if __name__ == "__main__":
    main()
