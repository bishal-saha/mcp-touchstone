"""JSON-RPC 2.0 messages, built and parsed without validation.

mcp-touchstone has to see exactly what a server sends, including messages that are broken. So the
parser never raises: anything it cannot classify comes back as an ``invalid`` message with the raw
text and a short reason. Checks decide what is wrong; this module only describes what arrived.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Literal

RequestId = int | str
Kind = Literal["response", "error", "notification", "request", "invalid"]

JSONRPC_VERSION = "2.0"


@dataclass(frozen=True)
class Incoming:
    """One message read from a server, classified but not validated."""

    kind: Kind
    raw: str
    payload: dict[str, Any] | None = None
    id: RequestId | None = None
    method: str | None = None
    problem: str | None = None


def _invalid(raw: str, problem: str, payload: dict[str, Any] | None = None) -> Incoming:
    return Incoming(kind="invalid", raw=raw, payload=payload, problem=problem)


def _valid_id(value: object) -> bool:
    # bool is a subclass of int in Python, but JSON-RPC ids are strings or numbers only.
    return isinstance(value, str) or (isinstance(value, int) and not isinstance(value, bool))


# Far deeper than any real JSON-RPC message. Checked explicitly, before parsing, so the verdict is
# the same on every machine: Python 3.14 limits nesting by the real C stack, so a deep line
# overflows on one machine and parses to the end (a plain "not JSON") on another with a bigger
# stack, such as a CI runner.
MAX_NESTING = 512


def _nested_too_deeply(line: str) -> bool:
    # Cheap pre-check in C: a line with few brackets cannot be too deep.
    if line.count("[") + line.count("{") <= MAX_NESTING:
        return False
    depth = 0
    in_string = escaped = False
    for ch in line:
        if in_string:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
        elif ch == '"':
            in_string = True
        elif ch in "[{":
            depth += 1
            if depth > MAX_NESTING:
                return True
        elif ch in "]}":
            depth -= 1
    return False


def parse_line(line: str) -> Incoming:
    """Classify one line of server output. Never raises."""
    if _nested_too_deeply(line):
        return _invalid(line, "nested too deeply")
    try:
        data = json.loads(line)
    except RecursionError:  # safety net: the explicit check above should catch it first
        return _invalid(line, "nested too deeply")
    except ValueError:
        return _invalid(line, "not JSON")
    if not isinstance(data, dict):
        return _invalid(line, "not a JSON object")
    if data.get("jsonrpc") != JSONRPC_VERSION:
        return _invalid(line, 'missing or wrong "jsonrpc" (must be "2.0")', data)

    has_id = "id" in data
    # JSON-RPC allows "id": null only on an error the server could not tie to a request.
    null_id_error = has_id and data["id"] is None and "error" in data and "method" not in data
    if has_id and not null_id_error and not _valid_id(data["id"]):
        return _invalid(line, "id must be a string or an integer", data)
    msg_id: RequestId | None = data["id"] if has_id else None

    if "method" in data:
        method = data["method"]
        if not isinstance(method, str):
            return _invalid(line, "method must be a string", data)
        kind: Kind = "request" if has_id else "notification"
        return Incoming(kind=kind, raw=line, payload=data, id=msg_id, method=method)

    has_result, has_error = "result" in data, "error" in data
    if has_result and has_error:
        return _invalid(line, "has both result and error", data)
    if not (has_result or has_error):
        return _invalid(line, "has neither method, result nor error", data)
    return Incoming(kind="error" if has_error else "response", raw=line, payload=data, id=msg_id)


def request(id: RequestId, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
    """Build a JSON-RPC request object."""
    message: dict[str, Any] = {"jsonrpc": JSONRPC_VERSION, "id": id, "method": method}
    if params is not None:
        message["params"] = params
    return message


def notification(method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
    """Build a JSON-RPC notification object (no id, so no reply is expected)."""
    message: dict[str, Any] = {"jsonrpc": JSONRPC_VERSION, "method": method}
    if params is not None:
        message["params"] = params
    return message


def encode(message: dict[str, Any]) -> bytes:
    """Encode one message as a single line, as the stdio transport requires."""
    # ensure_ascii: text from a server may hold lone surrogates ("\ud800"), which cannot be
    # encoded as UTF-8; as \u escapes they round-trip exactly.
    text = json.dumps(message, separators=(",", ":"), ensure_ascii=True)
    if "\n" in text:  # json.dumps escapes newlines inside strings, so this never happens
        raise ValueError("encoded message contains a newline")
    return text.encode() + b"\n"


class IdAllocator:
    """Hands out request ids 1, 2, 3, ..."""

    def __init__(self) -> None:
        self._last = 0

    def next(self) -> int:
        self._last += 1
        return self._last
