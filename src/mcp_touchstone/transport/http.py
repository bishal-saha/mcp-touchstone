"""The Streamable HTTP transport: one HTTP POST per JSON-RPC message.

A server answers a request either with one JSON object or with a Server-Sent Events (SSE) stream
that carries notifications first and the final response last. Errors can arrive before JSON-RPC
(an HTTP status with an empty body), so every reply keeps its HTTP status and headers.

Legacy servers (2025-11-25) may hand out a session id in the ``Mcp-Session-Id`` header; it is sent
back on every later request and the session is ended with HTTP DELETE on close. Modern servers
(2026-07-28) have no sessions.
"""

from __future__ import annotations

import time
from collections import Counter
from collections.abc import Mapping
from types import TracebackType
from typing import Any, Literal, Self

import anyio
import httpx

from mcp_touchstone import jsonrpc
from mcp_touchstone.jsonrpc import Incoming
from mcp_touchstone.transport import Reply, RequestTimeout, TransportError

ACCEPT = "application/json, text/event-stream"
SESSION_HEADER = "Mcp-Session-Id"


def parse_sse(text: str) -> list[str]:
    """Return the ``data`` payload of every event in an SSE body.

    Follows the SSE format: events end at a blank line, several ``data:`` lines join with ``\\n``,
    one space after the colon is dropped, comments (``:``) and other fields are ignored.
    """
    events: list[str] = []
    data: list[str] = []
    for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if line == "":
            if data:
                events.append("\n".join(data))
                data = []
        elif line.startswith("data:"):
            value = line[5:]
            data.append(value[1:] if value.startswith(" ") else value)
    if data:
        events.append("\n".join(data))
    return events


class HttpConnection:
    kind: Literal["stdio", "http"] = "http"

    def __init__(
        self,
        url: str,
        *,
        headers: Mapping[str, str] | None = None,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.url = url
        self.headers = dict(headers or {})
        self.calls: Counter[str] = Counter()
        self.session_id: str | None = None
        self.invalid_messages: list[Incoming] = []
        self.stray: list[Incoming] = []
        self.notify_statuses: list[tuple[str, int]] = []
        self._client = client
        self._owns_client = client is None
        self._ids = jsonrpc.IdAllocator()

    async def __aenter__(self) -> Self:
        if self._client is None:
            self._client = httpx.AsyncClient(follow_redirects=False)
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        client = self._client
        if client is None:
            return
        with anyio.CancelScope(shield=True):
            if self.session_id is not None:
                self.calls["HTTP DELETE"] += 1
                try:
                    await client.delete(self.url, headers=self._headers(None), timeout=5)
                except httpx.HTTPError:
                    pass
                self.session_id = None
            if self._owns_client:
                await client.aclose()
        self._client = None

    def _headers(self, extra: Mapping[str, str] | None) -> dict[str, str]:
        headers = {"Content-Type": "application/json", "Accept": ACCEPT, **self.headers}
        headers.update(extra or {})
        if self.session_id is not None:
            headers[SESSION_HEADER] = self.session_id
        return headers

    async def _post(
        self,
        message: dict[str, Any],
        method: str,
        timeout: float,
        headers: Mapping[str, str] | None,
    ) -> httpx.Response:
        if self._client is None:
            raise TransportError("connection is not open")
        self.calls[method] += 1
        try:
            with anyio.fail_after(timeout):
                response = await self._client.post(
                    self.url,
                    content=jsonrpc.encode(message),
                    headers=self._headers(headers),
                    timeout=timeout,
                )
        except (TimeoutError, httpx.TimeoutException):
            raise RequestTimeout(f"{method}: no reply within {timeout:g} s") from None
        except httpx.HTTPError as exc:
            raise TransportError(f"{method}: {exc.__class__.__name__}: {exc}") from exc
        if session := response.headers.get(SESSION_HEADER):
            self.session_id = session
        return response

    async def request(
        self,
        method: str,
        params: dict[str, Any] | None = None,
        *,
        timeout: float,
        headers: Mapping[str, str] | None = None,
    ) -> Reply:
        request_id = self._ids.next()
        start = time.monotonic()
        response = await self._post(
            jsonrpc.request(request_id, method, params), method, timeout, headers
        )
        text = response.text
        content_type = response.headers.get("content-type", "").split(";")[0].strip().lower()
        payloads = parse_sse(text) if content_type == "text/event-stream" else [text]

        final: Incoming | None = None
        notifications: list[Incoming] = []
        for payload in payloads:
            if not payload.strip():
                continue
            message = jsonrpc.parse_line(payload)
            if message.kind == "notification":
                notifications.append(message)
            elif (
                message.kind in ("response", "error")
                and final is None
                and (message.id == request_id or (message.kind == "error" and message.id is None))
            ):
                final = message
            elif message.kind == "invalid":
                self.invalid_messages.append(message)
            else:
                self.stray.append(message)

        body = (final.payload or {}) if final is not None else {}
        return Reply(
            id=request_id,
            result=body.get("result"),
            error=body.get("error"),
            raw=text,
            notifications=notifications,
            elapsed=time.monotonic() - start,
            http_status=response.status_code,
            http_headers=dict(response.headers),
        )

    async def notify(
        self,
        method: str,
        params: dict[str, Any] | None = None,
        *,
        headers: Mapping[str, str] | None = None,
    ) -> None:
        """POST a notification. The spec expects ``202 Accepted``; the status is recorded."""
        response = await self._post(jsonrpc.notification(method, params), method, 10.0, headers)
        self.notify_statuses.append((method, response.status_code))
