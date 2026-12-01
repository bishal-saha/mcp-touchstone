"""The Streamable HTTP transport: one HTTP POST per JSON-RPC message.

A server answers a request either with one JSON object or with a Server-Sent Events (SSE) stream
that carries notifications first and the final response last. Errors can arrive before JSON-RPC
(an HTTP status with an empty body), so every reply keeps its HTTP status and headers.

Legacy servers (2025-11-25) may hand out a session id in the ``Mcp-Session-Id`` header; it is sent
back on every later request and the session is ended with HTTP DELETE on close. Modern servers
(2026-07-28) have no sessions.

Bodies are read as a stream: at most ``MAX_BODY_CHARS`` characters are accepted (a decompression
bomb or an endless stream is refused), and an SSE response returns as soon as its final message
arrives, even if the server leaves the stream open.
"""

from __future__ import annotations

import json
import time
from collections import Counter
from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass, replace
from types import TracebackType
from typing import Any, Literal, Self

import anyio
import httpx

from mcp_touchstone import jsonrpc
from mcp_touchstone.jsonrpc import Incoming
from mcp_touchstone.transport import (
    MAX_RECORDED,
    RAW_LIMIT,
    Reply,
    RequestTimeout,
    TransportError,
    clip,
)

ACCEPT = "application/json, text/event-stream"
SESSION_HEADER = "Mcp-Session-Id"
VERSION_HEADER = "MCP-Protocol-Version"
MAX_BODY_CHARS = 16 * 1024 * 1024


class SseDecoder:
    """Turn SSE text, fed in chunks of any size, into the ``data`` payload of each event.

    Follows the SSE format: events end at a blank line, several ``data:`` lines join with ``\\n``,
    one space after the colon is dropped, comments (``:``) and other fields are ignored. Lines may
    end in ``\\n``, ``\\r\\n`` or ``\\r``.
    """

    def __init__(self) -> None:
        self._buffer = ""
        self._data: list[str] = []

    def feed(self, chunk: str) -> list[str]:
        text = self._buffer + chunk
        held = ""
        if text.endswith("\r"):  # may be the first half of "\r\n": wait for the next chunk
            text, held = text[:-1], "\r"
        lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
        self._buffer = lines.pop() + held
        events: list[str] = []
        for line in lines:
            self._line(line, events)
        return events

    def finish(self) -> list[str]:
        events: list[str] = []
        if self._buffer.rstrip("\r"):
            self._line(self._buffer.rstrip("\r"), events)
        self._buffer = ""
        self._line("", events)
        return events

    def _line(self, line: str, events: list[str]) -> None:
        if line == "":
            if self._data:
                events.append("\n".join(self._data))
                self._data = []
        elif line.startswith("data:"):
            value = line[5:]
            self._data.append(value[1:] if value.startswith(" ") else value)


def parse_sse(text: str) -> list[str]:
    """Return the ``data`` payload of every event in a complete SSE body."""
    decoder = SseDecoder()
    return decoder.feed(text) + decoder.finish()


@dataclass(frozen=True)
class HttpResult:
    """A raw HTTP answer to a security probe (headers keyed in lower case by httpx)."""

    status: int
    headers: dict[str, str]
    body: str

    def json_result(self) -> bool:
        """True if the body is a JSON-RPC success, i.e. the request was carried out."""
        for payload in parse_sse(self.body) if "data:" in self.body else [self.body]:
            try:
                message = json.loads(payload)
            except ValueError:
                continue
            if isinstance(message, dict) and "result" in message:
                return True
        return False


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
        # Legacy (2025-11-25) servers hand out session ids; modern ones must not. Once a server is
        # known to be modern, ids are ignored so a stray one never leaks into later requests.
        self.track_sessions = True
        self.invalid_messages: list[Incoming] = []
        self.stray: list[Incoming] = []
        self.notify_statuses: list[tuple[str, int]] = []
        self.dropped: Counter[str] = Counter()
        self._version_header: str | None = None  # last MCP-Protocol-Version sent
        self.last_stream_id: int | None = None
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
                    extra = {VERSION_HEADER: self._version_header} if self._version_header else None
                    await client.delete(self.url, headers=self._headers(extra), timeout=5)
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

    def _record(self, name: str, message: Incoming) -> None:
        records: list[Incoming] = getattr(self, name)
        if len(records) >= MAX_RECORDED:
            self.dropped[name] += 1
        else:
            records.append(message)

    async def request(
        self,
        method: str,
        params: dict[str, Any] | None = None,
        *,
        timeout: float,
        headers: Mapping[str, str] | None = None,
    ) -> Reply:
        if self._client is None:
            raise TransportError("connection is not open")
        request_id = self._ids.next()
        start = time.monotonic()
        all_headers = self._headers(headers)
        self._remember_version(all_headers)
        self.calls[method] += 1
        try:
            with anyio.fail_after(timeout):
                async with self._client.stream(
                    "POST",
                    self.url,
                    content=jsonrpc.encode(jsonrpc.request(request_id, method, params)),
                    headers=all_headers,
                    timeout=timeout,
                ) as response:
                    if self.track_sessions and (session := response.headers.get(SESSION_HEADER)):
                        self.session_id = session
                    final, notifications, raw, size = await self._read(response, request_id, method)
        except (TimeoutError, httpx.TimeoutException):
            raise RequestTimeout(f"{method}: no reply within {timeout:g} s") from None
        except httpx.HTTPError as exc:
            raise TransportError(f"{method}: {exc.__class__.__name__}: {exc}") from exc

        body = (final.payload or {}) if final is not None else {}
        return Reply(
            id=request_id,
            result=body.get("result"),
            error=body.get("error"),
            raw=raw,
            size=size,
            notifications=notifications,
            elapsed=time.monotonic() - start,
            http_status=response.status_code,
            http_headers=dict(response.headers),
        )

    async def _read(
        self, response: httpx.Response, request_id: int, method: str
    ) -> tuple[Incoming | None, list[Incoming], str, int]:
        """Read the body up to the size limit; for SSE, stop at the final message."""
        content_type = response.headers.get("content-type", "").split(";")[0].strip().lower()
        sse = SseDecoder() if content_type == "text/event-stream" else None
        final: Incoming | None = None
        notifications: list[Incoming] = []
        parts: list[str] = []  # JSON: the whole body (bounded by MAX_BODY_CHARS); SSE: a prefix
        size = 0

        def handle(payload: str) -> None:
            nonlocal final
            if not payload.strip():
                return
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
                self._record("invalid_messages", replace(message, raw=clip(message.raw)))
            else:
                self._record("stray", replace(message, raw=clip(message.raw)))

        async for chunk in response.aiter_text():
            size += len(chunk)
            if size > MAX_BODY_CHARS:
                raise TransportError(
                    f"{method}: response body larger than {MAX_BODY_CHARS} characters"
                )
            if sse is None or size - len(chunk) < RAW_LIMIT:
                parts.append(chunk)
            if sse is not None:
                for payload in sse.feed(chunk):
                    handle(payload)
                if final is not None:
                    break  # the server may leave the stream open; we have what we need
        text = "".join(parts)
        if sse is None:
            handle(text)
        elif final is None:
            for payload in sse.finish():
                handle(payload)
        return final, notifications, clip(text), size

    async def stream_events(
        self,
        method: str,
        params: dict[str, Any] | None,
        *,
        headers: Mapping[str, str] | None = None,
        timeout: float,
        until: Callable[[Incoming], bool],
    ) -> tuple[int, list[Incoming]]:
        """POST a request whose answer is a long-lived SSE stream; collect messages until
        ``until`` is true, the stream ends or ``timeout`` passes (never raises on timeout).
        Closing the stream afterwards is the HTTP way to cancel the request."""
        if self._client is None:
            raise TransportError("connection is not open")
        self.calls[method] += 1
        messages: list[Incoming] = []
        status = 0
        request_id = self._ids.next()
        with anyio.move_on_after(timeout):
            try:
                async with self._client.stream(
                    "POST",
                    self.url,
                    content=jsonrpc.encode(jsonrpc.request(request_id, method, params)),
                    headers=self._headers(headers),
                    timeout=timeout + 5,  # our own deadline above ends the wait, not httpx
                ) as response:
                    status = response.status_code
                    content_type = response.headers.get("content-type", "").split(";")[0].strip()
                    decoder = SseDecoder() if content_type == "text/event-stream" else None
                    body: list[str] = []
                    size = 0
                    async for chunk in response.aiter_text():
                        size += len(chunk)
                        if size > MAX_BODY_CHARS:
                            break
                        if decoder is None:
                            body.append(chunk)  # a JSON answer: parse it whole at the end
                            continue
                        for payload in decoder.feed(chunk):
                            if payload.strip():
                                messages.append(jsonrpc.parse_line(payload))
                        if any(until(m) for m in messages):
                            break
                    if decoder is None and "".join(body).strip():
                        messages.append(jsonrpc.parse_line("".join(body)))
            except httpx.TimeoutException:
                pass  # documented: a timeout ends the wait, it is not an error
            except httpx.HTTPError as exc:
                raise TransportError(f"{method}: {exc.__class__.__name__}: {exc}") from exc
        self.last_stream_id = request_id
        return status, messages

    async def post_raw(
        self, body: bytes, *, headers: Mapping[str, str] | None = None, timeout: float = 10.0
    ) -> tuple[int, str]:
        """POST bytes exactly as given (robustness checks send broken JSON); (status, body)."""
        if self._client is None:
            raise TransportError("connection is not open")
        self.calls["HTTP POST (raw)"] += 1
        try:
            with anyio.fail_after(timeout):
                response = await self._client.post(
                    self.url, content=body, headers=self._headers(headers), timeout=timeout
                )
        except (TimeoutError, httpx.TimeoutException):
            raise RequestTimeout(f"raw POST: no answer within {timeout:g} s") from None
        except httpx.HTTPError as exc:
            raise TransportError(f"raw POST: {exc.__class__.__name__}: {exc}") from exc
        return response.status_code, response.text[:RAW_LIMIT]

    async def exchange(
        self,
        method: str,
        params: dict[str, Any] | None,
        *,
        headers: Mapping[str, str] | None = None,
        drop: Collection[str] = (),
        timeout: float = 10.0,
    ) -> HttpResult:
        """POST one request with headers added (``headers``) or removed (``drop``, any case),
        for security probes: a foreign Origin, no credentials, a bad token. The answer is
        returned as raw HTTP, never matched against pending requests."""
        if self._client is None:
            raise TransportError("connection is not open")
        self.calls[f"{method} (security probe)"] += 1
        lowered = {name.lower() for name in drop}
        # Drop from the connection's own headers first, then add the probe's: a probe may
        # replace a header (a bad token for the real one).
        sent = {k: v for k, v in self._headers(None).items() if k.lower() not in lowered}
        sent.update(headers or {})
        body = jsonrpc.encode(jsonrpc.request(self._ids.next(), method, params))
        try:
            with anyio.fail_after(timeout):
                response = await self._client.post(
                    self.url, content=body, headers=sent, timeout=timeout
                )
        except (TimeoutError, httpx.TimeoutException):
            raise RequestTimeout(f"{method}: no answer within {timeout:g} s") from None
        except httpx.HTTPError as exc:
            raise TransportError(f"{method}: {exc.__class__.__name__}: {exc}") from exc
        return HttpResult(response.status_code, dict(response.headers), response.text[:RAW_LIMIT])

    async def fetch(self, url: str, *, timeout: float = 10.0) -> HttpResult:
        """GET a document (OAuth metadata) without the configured headers: credentials meant
        for the MCP endpoint are never sent to another URL."""
        if self._client is None:
            raise TransportError("connection is not open")
        self.calls["HTTP GET (metadata)"] += 1
        try:
            with anyio.fail_after(timeout):
                response = await self._client.get(
                    url, headers={"Accept": "application/json"}, timeout=timeout
                )
        except (TimeoutError, httpx.TimeoutException):
            raise RequestTimeout(f"GET {url}: no answer within {timeout:g} s") from None
        except httpx.HTTPError as exc:
            raise TransportError(f"GET {url}: {exc.__class__.__name__}: {exc}") from exc
        return HttpResult(response.status_code, dict(response.headers), response.text[:RAW_LIMIT])

    async def http_get(self, *, timeout: float = 10.0) -> int:
        """Send a bare GET to the MCP endpoint and return the status (2026-07-28 expects 405)."""
        if self._client is None:
            raise TransportError("connection is not open")
        self.calls["HTTP GET"] += 1
        try:
            with anyio.fail_after(timeout):
                async with self._client.stream(
                    "GET", self.url, headers={"Accept": "text/event-stream"}, timeout=timeout
                ) as response:
                    return response.status_code  # the body is never read: it may never end
        except (TimeoutError, httpx.TimeoutException):
            raise RequestTimeout(f"GET: no answer within {timeout:g} s") from None
        except httpx.HTTPError as exc:
            raise TransportError(f"GET: {exc.__class__.__name__}: {exc}") from exc

    def _remember_version(self, headers: Mapping[str, str]) -> None:
        for name, value in headers.items():
            if name.lower() == VERSION_HEADER.lower():
                self._version_header = value

    async def notify(
        self,
        method: str,
        params: dict[str, Any] | None = None,
        *,
        headers: Mapping[str, str] | None = None,
    ) -> None:
        """POST a notification. The spec expects ``202 Accepted``; the status is recorded."""
        if self._client is None:
            raise TransportError("connection is not open")
        all_headers = self._headers(headers)
        self._remember_version(all_headers)
        self.calls[method] += 1
        try:
            with anyio.fail_after(10):
                response = await self._client.post(
                    self.url,
                    content=jsonrpc.encode(jsonrpc.notification(method, params)),
                    headers=all_headers,
                    timeout=10,
                )
        except (TimeoutError, httpx.TimeoutException):
            raise RequestTimeout(f"{method}: no answer within 10 s") from None
        except httpx.HTTPError as exc:
            raise TransportError(f"{method}: {exc.__class__.__name__}: {exc}") from exc
        if self.track_sessions and (session := response.headers.get(SESSION_HEADER)):
            self.session_id = session
        self.notify_statuses.append((method, response.status_code))
