"""Tiny helpers for proving-ground servers. Standard library only, stdio only.

Each server in this folder is deliberately simple, so that its one defect is easy to see.
"""

from __future__ import annotations

import json
import sys
from collections.abc import Callable
from typing import Any

MODERN = "2026-07-28"
LEGACY = "2025-11-25"
META_VERSION = "io.modelcontextprotocol/protocolVersion"

Handler = Callable[[dict[str, Any]], dict[str, Any]]


class RpcError(Exception):
    def __init__(self, code: int, message: str, data: Any = None) -> None:
        super().__init__(message)
        self.code, self.message, self.data = code, message, data


def write(message: dict[str, Any]) -> None:
    sys.stdout.write(json.dumps(message) + "\n")
    sys.stdout.flush()


def modern(result: dict[str, Any], *, cacheable: bool = True) -> dict[str, Any]:
    """Add the fields every 2026-07-28 result carries (and cacheable ones too)."""
    extra: dict[str, Any] = {"resultType": "complete"}
    if cacheable:
        extra |= {"ttlMs": 0, "cacheScope": "public"}
    return {**result, **extra}


def require_modern_version(params: dict[str, Any]) -> None:
    requested = (params.get("_meta") or {}).get(META_VERSION)
    if requested != MODERN:
        raise RpcError(
            -32022, "Unsupported protocol version", {"supported": [MODERN], "requested": requested}
        )


def discover_result(capabilities: dict[str, Any], name: str) -> dict[str, Any]:
    return modern(
        {
            "supportedVersions": [MODERN],
            "capabilities": capabilities,
            "_meta": {"io.modelcontextprotocol/serverInfo": {"name": name, "version": "1.0.0"}},
        }
    )


def serve(handlers: dict[str, Handler], *, check_modern: bool = True) -> None:
    """Answer requests from stdin until it closes. Unknown methods get -32601."""
    for line in sys.stdin:
        try:
            message = json.loads(line)
        except ValueError:
            write(
                {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}}
            )
            continue
        if "id" not in message:  # notifications need no answer
            continue
        method, params = message.get("method"), message.get("params") or {}
        handler = handlers.get(method)
        try:
            if handler is None:
                raise RpcError(-32601, "Method not found")
            if check_modern:
                require_modern_version(params)
            write({"jsonrpc": "2.0", "id": message["id"], "result": handler(params)})
        except RpcError as exc:
            error: dict[str, Any] = {"code": exc.code, "message": exc.message}
            if exc.data is not None:
                error["data"] = exc.data
            write({"jsonrpc": "2.0", "id": message["id"], "error": error})


TOOLS = [
    {
        "name": "get_weather",
        "description": "Current weather for one city.",
        "inputSchema": {
            "type": "object",
            "properties": {"city": {"type": "string", "description": "City name"}},
            "required": ["city"],
        },
        "annotations": {"readOnlyHint": True},
    },
    {
        "name": "list_cities",
        "description": "Cities the weather source knows.",
        "inputSchema": {"type": "object", "properties": {}},
        "annotations": {"readOnlyHint": True},
    },
]
