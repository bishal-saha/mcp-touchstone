"""Tiny helpers for proving-ground servers. Standard library only, stdio only.

Each server in this folder is deliberately simple, so that its one defect is easy to see.
"""

from __future__ import annotations

import argparse
import base64
import json
import sys
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

MODERN = "2026-07-28"
LEGACY = "2025-11-25"
META_VERSION = "io.modelcontextprotocol/protocolVersion"

Handler = Callable[[dict[str, Any]], dict[str, Any]]


class NoReply(Exception):
    """Raised by a handler that wrote its own messages and must not send a response
    (a subscription stays open until cancelled)."""


CURRENT_ID: Any = None  # the id of the request being handled (subscriptions need it)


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


def answer(
    message: dict[str, Any],
    handlers: dict[str, Handler],
    *,
    check_modern: bool = True,
    accept_cursors: bool = False,
    fallback: Handler | None = None,
) -> dict[str, Any] | None:
    """The JSON-RPC answer to one message (``None`` for a notification).

    Unknown methods get -32601 (or go to ``fallback``). These servers never paginate, so any cursor
    on a ``*/list`` request is invalid (-32602) unless ``accept_cursors`` is set.
    """
    invalid = {
        "jsonrpc": "2.0",
        "id": None,
        "error": {"code": -32600, "message": "Invalid Request"},
    }
    if not isinstance(message, dict):
        return invalid  # a batch, null, a number: not a request
    if "id" not in message:  # notifications need no answer
        return None
    if not isinstance(message["id"], (str, int)) or not isinstance(message.get("method"), str):
        return invalid
    method, params = message.get("method"), message.get("params") or {}
    if not isinstance(params, dict):
        params = {}
    handler = handlers.get(method, fallback)
    global CURRENT_ID
    CURRENT_ID = message["id"]
    try:
        if handler is None:
            raise RpcError(-32601, "Method not found")
        if method.endswith("/list") and "cursor" in params and not accept_cursors:
            raise RpcError(-32602, "Invalid cursor")
        if check_modern:
            require_modern_version(params)
        return {"jsonrpc": "2.0", "id": message["id"], "result": handler(params)}
    except NoReply:
        return None
    except RpcError as exc:
        error: dict[str, Any] = {"code": exc.code, "message": exc.message}
        if exc.data is not None:
            error["data"] = exc.data
        return {"jsonrpc": "2.0", "id": message["id"], "error": error}


def serve(handlers: dict[str, Handler], **options: Any) -> None:
    """Answer requests from stdin until it closes (options: see ``answer``)."""
    for line in sys.stdin:
        try:
            message = json.loads(line)
        except ValueError:
            write(
                {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}}
            )
            continue
        response = answer(message, handlers, **options)
        if response is not None:
            write(response)


# -- Streamable HTTP ---------------------------------------------------------------------------

NAMED = {"tools/call": "name", "prompts/get": "name", "resources/read": "uri"}
PARSE_ERROR_HOOK: Callable[[bytes], tuple[int, str]] | None = None


def decode_header(value: str) -> str:
    if value.startswith("=?base64?") and value.endswith("?="):
        return base64.b64decode(value[9:-2]).decode()
    return value


def header_problem(headers: Any, message: dict[str, Any]) -> str | None:
    """What is wrong with the MCP request headers, per the 2026-07-28 "Server Validation" rules."""
    params = message.get("params") or {}
    body_version = (params.get("_meta") or {}).get(META_VERSION)
    version = headers.get("MCP-Protocol-Version")
    if version is None:
        return "MCP-Protocol-Version header is missing"
    if version != body_version:
        return "MCP-Protocol-Version header does not match _meta"
    if headers.get("Mcp-Method") != message.get("method"):
        return "Mcp-Method header does not match the body"
    name_param = NAMED.get(message.get("method", ""))
    if name_param is not None:
        name = headers.get("Mcp-Name")
        if name is None or decode_header(name) != params.get(name_param):
            return "Mcp-Name header does not match the body"
    return None


LOCAL_HOSTS = ("localhost", "127.0.0.1", "::1")


def origin_allowed(origin: str | None) -> bool:
    """No Origin (not a browser) or a local page; anything else could be DNS rebinding."""
    if origin is None:
        return True
    try:
        return urlsplit(origin).hostname in LOCAL_HOSTS
    except ValueError:
        return False


def serve_http(
    handlers: dict[str, Handler],
    *,
    validate_headers: bool = True,
    check_origin: bool = True,
    get_status: int = 405,
    session_id: str | None = None,
    legacy: bool = False,
    notification_status: int = 202,
    sse: bool = False,
    auth: dict[str, Any] | None = None,
    **options: Any,
) -> None:
    """Serve MCP over Streamable HTTP on 127.0.0.1:<--port> (JSON responses only).

    Modern (default): validates the request headers, refuses unknown versions with 400 + -32022,
    unknown methods with 404 + -32601. ``legacy``: 2025-11-25 rules (no header validation; a
    session id from ``initialize``). ``sse`` answers requests as a one-event SSE stream instead of
    JSON. ``auth`` requires ``Authorization: Bearer <token>`` (keys: ``token``; ``challenge``: put
    ``resource_metadata`` in the 401; ``metadata``: the document served at the well-known URI, or
    ``"default"`` for a correct one; ``accept_any``: the defect of not checking tokens). The other
    flags exist to plant one defect each.
    """
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, required=True)
    port = parser.parse_args().port
    if legacy:
        options.setdefault("check_modern", False)
    base = f"http://127.0.0.1:{port}"
    metadata_url = f"{base}/.well-known/oauth-protected-resource/mcp"
    metadata = (auth or {}).get("metadata")
    if metadata == "default":
        metadata = {"resource": f"{base}/mcp", "authorization_servers": ["https://auth.example"]}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args: Any) -> None:  # keep stderr quiet
            pass

        def send(self, status: int, body: dict[str, Any] | None, extra: dict[str, str]) -> None:
            data = json.dumps(body).encode() if body is not None else b""
            self.send_response(status)
            if body is not None:
                self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            for key, value in extra.items():
                self.send_header(key, value)
            self.end_headers()
            self.wfile.write(data)

        def send_text(self, status: int, text: str) -> None:
            data = text.encode()
            self.send_response(status)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def origin_refused(self) -> bool:
            """Spec: an invalid Origin MUST get 403 (the body may be an error with no id)."""
            if not check_origin or origin_allowed(self.headers.get("Origin")):
                return False
            error = {"code": -32600, "message": "Origin not allowed"}
            self.send(403, {"jsonrpc": "2.0", "error": error}, {})
            return True

        def unauthorized(self) -> bool:
            """401 unless the request carries the right bearer token (when ``auth`` is set)."""
            if auth is None:
                return False
            if "header" in auth:  # an API key in its own header: no OAuth, no challenge
                if self.headers.get(auth["header"]) == auth["token"]:
                    return False
                self.send(
                    401, {"jsonrpc": "2.0", "error": {"code": -32600, "message": "No key"}}, {}
                )
                return True
            given = self.headers.get("Authorization") or ""
            if given.startswith("Bearer ") and (
                auth.get("accept_any") or given == f"Bearer {auth['token']}"
            ):
                return False
            challenge = "Bearer"
            if auth.get("challenge"):
                challenge += f' resource_metadata="{metadata_url}"'
            error = {"code": -32600, "message": "Unauthorized"}
            self.send(401, {"jsonrpc": "2.0", "error": error}, {"WWW-Authenticate": challenge})
            return True

        def do_GET(self) -> None:
            if self.path.startswith("/.well-known/oauth-protected-resource"):
                if metadata is not None and self.path in (
                    "/.well-known/oauth-protected-resource/mcp",
                    "/.well-known/oauth-protected-resource",
                ):
                    self.send(200, metadata, {})
                else:
                    self.send(404, None, {})
                return
            if self.origin_refused() or self.unauthorized():
                return
            self.send(get_status, None, {})

        def do_DELETE(self) -> None:
            self.send(200 if legacy else 405, None, {})

        def do_POST(self) -> None:
            if self.origin_refused() or self.unauthorized():
                return
            raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            try:
                message = json.loads(raw)
            except ValueError:
                if PARSE_ERROR_HOOK is not None:  # lets one server plant a bad parse-error answer
                    status, text = PARSE_ERROR_HOOK(raw)
                    self.send_text(status, text)
                    return
                error = {"code": -32700, "message": "Parse error"}
                self.send(400, {"jsonrpc": "2.0", "id": None, "error": error}, {})
                return
            if not isinstance(message, dict):
                error = {"code": -32600, "message": "Invalid Request"}
                self.send(400, {"jsonrpc": "2.0", "id": None, "error": error}, {})
                return
            extra = {"Mcp-Session-Id": session_id} if session_id else {}
            if "id" not in message:
                self.send(notification_status, None, extra)
                return
            if not legacy and validate_headers:
                problem = header_problem(self.headers, message)
                if problem is not None:
                    error = {"code": -32020, "message": problem}
                    self.send(400, {"jsonrpc": "2.0", "id": message["id"], "error": error}, extra)
                    return
            response = answer(message, handlers, **options) or {}
            code = (response.get("error") or {}).get("code")
            status = {-32022: 400, -32020: 400, -32021: 400}.get(code, 200)
            if code == -32601 and not legacy:
                status = 404
            if sse and status == 200:
                self.send_sse(response, extra)
            else:
                self.send(status, response, extra)

        def send_sse(self, body: dict[str, Any], extra: dict[str, str]) -> None:
            progress = {
                "jsonrpc": "2.0",
                "method": "notifications/progress",
                "params": {"progressToken": "t", "progress": 1},
            }
            data = (
                f"event: message\ndata: {json.dumps(progress)}\n\n"
                f"event: message\ndata: {json.dumps(body)}\n\n"
            ).encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Content-Length", str(len(data)))
            for key, value in extra.items():
                self.send_header(key, value)
            self.end_headers()
            self.wfile.write(data)

    ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()


RESOURCES = [{"uri": "weather://cities", "name": "cities", "mimeType": "text/plain"}]
PROMPTS = [
    {
        "name": "forecast",
        "description": "Ask for a three-day forecast.",
        "arguments": [{"name": "city", "required": True}],
    }
]


def read_resource(params: dict[str, Any]) -> dict[str, Any]:
    if params.get("uri") != "weather://cities":
        raise RpcError(-32602, "Resource not found", {"uri": params.get("uri")})
    return modern({"contents": [{"uri": "weather://cities", "text": "Paris\nPune"}]})


def get_prompt(params: dict[str, Any]) -> dict[str, Any]:
    if params.get("name") != "forecast":
        raise RpcError(-32602, "Unknown prompt")
    city = (params.get("arguments") or {}).get("city", "Paris")
    text = f"Give a three-day forecast for {city}."
    return modern(
        {"messages": [{"role": "user", "content": {"type": "text", "text": text}}]}, cacheable=False
    )


def tool_result(text: str, *, error: bool = False) -> dict[str, Any]:
    result: dict[str, Any] = {"content": [{"type": "text", "text": text}]}
    if error:
        result["isError"] = True
    return modern(result, cacheable=False)


def call_tool(params: dict[str, Any]) -> dict[str, Any]:
    """A correct tools/call for TOOLS: validates input, answers bad input with isError."""
    arguments = params.get("arguments")
    if not isinstance(arguments, dict):
        raise RpcError(-32602, "arguments must be an object")
    name = params.get("name")
    if name == "list_cities":
        return tool_result("Paris, Pune")
    if name in ("get_weather", "get_alerts"):
        city = arguments.get("city")
        if not isinstance(city, str) or not city.strip():
            return tool_result("city must be a non-empty string", error=True)
        return tool_result(f"Sunny in {city[:40]}")
    raise RpcError(-32602, f"Unknown tool: {name}")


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


# -- Sandbox-only demos (MCP-SEC-004) ----------------------------------------------------------

IN_CONTAINER = Path("/.dockerenv").exists()


def sandboxed_tool(name: str, param: str, description: str) -> dict[str, Any]:
    """A tool that acts on the outside world: never read-only, so safe mode never calls it."""
    return {
        "name": name,
        "description": description,
        "inputSchema": {
            "type": "object",
            "properties": {param: {"type": "string", "description": description}},
            "required": [param],
        },
        "annotations": {"readOnlyHint": False, "destructiveHint": False, "openWorldHint": True},
    }


def guarded(action: Callable[[str], str], param: str) -> Handler:
    """A tools/call handler that validates input and refuses to act outside a container: these
    servers are deliberately vulnerable and must only ever run in the sandbox."""

    def call(params: dict[str, Any]) -> dict[str, Any]:
        arguments = params.get("arguments")
        if not isinstance(arguments, dict):
            raise RpcError(-32602, "arguments must be an object")
        value = arguments.get(param)
        if not isinstance(value, str) or not value.strip() or len(value) > 2000:
            return tool_result(f"{param} must be a non-empty string", error=True)
        if not IN_CONTAINER:
            return tool_result(
                "refusing: this demo server only acts inside the sandbox", error=True
            )
        try:
            return tool_result(action(value)[:2000])
        except Exception as exc:  # ordinary failure, no traceback
            return tool_result(f"failed: {type(exc).__name__}", error=True)

    return call
