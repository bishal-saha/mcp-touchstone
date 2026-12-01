"""The stdio transport: run the server as a child process and talk over its stdin/stdout.

One background task reads stdout line by line. A reply wakes the request that is waiting for its
id; everything else is kept for the checks to inspect:

* ``stdout_noise``: lines that are not valid JSON-RPC (the spec forbids them on stdout),
* ``notifications``: notifications from the server,
* ``server_requests``: requests from the server (answered at once with "method not found",
  or an empty result for ``ping``, so the server never waits on us),
* ``stray``: replies whose id we never sent, or that arrived after their request timed out.

A hostile server must not be able to crash, hang or exhaust mcp-touchstone: each list keeps at most
``MAX_RECORDED`` messages (the rest are counted in ``dropped``), raw text is clipped, a line that
cannot be processed is recorded as noise instead of killing the reader, writes are inside the
request timeout, and shutdown always kills the server's whole process group.
"""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import time
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from types import TracebackType
from typing import Any, Literal, Self

import anyio
from anyio.abc import Process, TaskGroup

from mcp_touchstone import jsonrpc
from mcp_touchstone.jsonrpc import Incoming, RequestId
from mcp_touchstone.protocol import METHOD_NOT_FOUND
from mcp_touchstone.transport import (
    MAX_RECORDED,
    Reply,
    RequestTimeout,
    TransportError,
    clip,
)

MAX_LINE_BYTES = 16 * 1024 * 1024


@dataclass
class _Pending:
    done: anyio.Event = field(default_factory=anyio.Event)
    message: Incoming | None = None
    failure: str | None = None


class StdioConnection:
    kind: Literal["stdio", "http"] = "stdio"

    def __init__(
        self,
        command: Sequence[str],
        *,
        env: Mapping[str, str] | None = None,
        cwd: str | None = None,
        stderr_limit: int = 64 * 1024,
        grace_seconds: float = 2.0,
    ) -> None:
        if not command:
            raise ValueError("command must not be empty")
        self.command = list(command)
        self.env = dict(env) if env is not None else None
        self.cwd = cwd
        self.stderr_limit = stderr_limit
        self.grace_seconds = grace_seconds

        self.calls: Counter[str] = Counter()
        self.stdout_noise: list[Incoming] = []
        self.notifications: list[Incoming] = []
        self.server_requests: list[Incoming] = []
        self.stray: list[Incoming] = []
        self.dropped: Counter[str] = Counter()
        self.last_request_id: RequestId | None = None
        self.sent_signal: anyio.Event | None = None  # set once the next request is written
        # Give an "id": null error to the only waiting request. Off while a check sends broken
        # messages on purpose: their null-id errors belong to them, not to the next request.
        self.match_null_id = True

        self._ids = jsonrpc.IdAllocator()
        self._pending: dict[RequestId, _Pending] = {}
        self._stderr = bytearray()
        self._write_lock = anyio.Lock()
        self._process: Process | None = None
        self._tasks: TaskGroup | None = None
        self._closed_reason: str | None = None
        self._closed = False
        # How the server stopped when we closed: it exited on its own when stdin closed ("eof"),
        # needed SIGTERM ("terminate") or SIGKILL ("kill"), or had already exited ("exited").
        self.shutdown: Literal["eof", "terminate", "kill", "exited"] | None = None

    # -- lifecycle -------------------------------------------------------------------------------

    async def __aenter__(self) -> Self:
        await self.start()
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        await self.aclose()

    async def start(self) -> None:
        try:
            self._process = await anyio.open_process(
                self.command,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                cwd=self.cwd,
                env=self.env,
                # Own process group, so shutdown also reaches children (npx -> node, uv -> python).
                start_new_session=sys.platform != "win32",
            )
        except OSError as exc:
            raise TransportError(f"could not start {self.command[0]!r}: {exc}") from exc
        self._tasks = anyio.create_task_group()
        await self._tasks.__aenter__()
        self._tasks.start_soon(self._read_stdout, self._process)
        self._tasks.start_soon(self._read_stderr, self._process)

    async def aclose(self) -> None:
        """Close stdin, wait; then terminate, wait; then kill. Bounded by 3 x grace_seconds.

        The whole process group is killed at the end even if the server itself already exited:
        children it started (``npx`` -> ``node``) would otherwise keep running.
        """
        if self._closed or self._process is None:
            return
        self._closed = True
        process = self._process
        stages: dict[signal.Signals | None, Literal["eof", "terminate", "kill"]] = {
            None: "eof",
            signal.SIGTERM: "terminate",
            signal.SIGKILL: "kill",
        }
        if process.returncode is not None:
            self.shutdown = "exited"
        with anyio.CancelScope(shield=True):
            try:
                if process.stdin is not None:
                    await process.stdin.aclose()
            except (anyio.BrokenResourceError, anyio.ClosedResourceError, OSError):
                pass
            for stop in (None, signal.SIGTERM, signal.SIGKILL):
                if stop is not None and process.returncode is None:
                    self._signal(process, stop)
                with anyio.move_on_after(self.grace_seconds):
                    await process.wait()
                if process.returncode is not None:
                    if self.shutdown is None:
                        self.shutdown = stages[stop]
                    break
            self._signal(process, signal.SIGKILL)
            self._fail_pending("connection closed")
        # The task group must be exited from the same cancel scope it was entered in.
        if self._tasks is not None:
            self._tasks.cancel_scope.cancel()
            await self._tasks.__aexit__(None, None, None)
        with anyio.CancelScope(shield=True):
            await process.aclose()  # closes the pipes

    @staticmethod
    def _signal(process: Process, sig: signal.Signals) -> None:
        try:
            if sys.platform != "win32":
                os.killpg(process.pid, sig)  # the group id is the server's pid (new session)
            elif sig == signal.SIGKILL:  # pragma: no cover - Windows
                process.kill()
            else:  # pragma: no cover - Windows
                process.terminate()
        except (ProcessLookupError, PermissionError):
            pass

    @property
    def returncode(self) -> int | None:
        return None if self._process is None else self._process.returncode

    @property
    def stderr_tail(self) -> str:
        return self._stderr.decode(errors="replace")

    # -- sending ---------------------------------------------------------------------------------

    async def request(
        self,
        method: str,
        params: dict[str, Any] | None = None,
        *,
        timeout: float,
        headers: Mapping[str, str] | None = None,  # ignored: stdio has no headers
    ) -> Reply:
        request_id = self._ids.next()
        self.last_request_id = request_id  # lets a check cancel the request it just started
        pending = _Pending()
        self._pending[request_id] = pending
        mark = len(self.notifications)
        start = time.monotonic()
        try:
            with anyio.fail_after(timeout):  # the write too: a server that never reads blocks it
                await self._send(jsonrpc.request(request_id, method, params), method)
                if self.sent_signal is not None:
                    self.sent_signal.set()
                await pending.done.wait()
        except TimeoutError:
            raise RequestTimeout(f"{method}: no reply within {timeout:g} s") from None
        finally:
            self._pending.pop(request_id, None)

        if pending.failure is not None or pending.message is None:
            raise TransportError(f"{method}: {pending.failure or 'no reply'}")
        message = pending.message
        payload = message.payload or {}
        return Reply(
            id=request_id,
            result=payload.get("result"),
            error=payload.get("error"),
            raw=clip(message.raw),
            size=len(message.raw),
            notifications=self.notifications[mark:],
            elapsed=time.monotonic() - start,
        )

    async def notify(
        self,
        method: str,
        params: dict[str, Any] | None = None,
        *,
        headers: Mapping[str, str] | None = None,
    ) -> None:
        await self._send(jsonrpc.notification(method, params), method)

    async def send_raw(self, data: bytes) -> None:
        """Write bytes as they are. Robustness checks use this to send broken messages."""
        await self._write(data)

    async def _send(self, message: dict[str, Any], method: str) -> None:
        self.calls[method] += 1
        await self._write(jsonrpc.encode(message))

    async def _write(self, data: bytes) -> None:
        if self._closed_reason is not None:
            raise TransportError(self._closed_reason)
        if self._process is None or self._process.stdin is None:
            raise TransportError("connection is not started")
        async with self._write_lock:
            try:
                await self._process.stdin.send(data)
            except (anyio.BrokenResourceError, anyio.ClosedResourceError, OSError) as exc:
                raise TransportError(f"server stdin closed: {exc}") from exc

    # -- receiving -------------------------------------------------------------------------------

    async def _read_stdout(self, process: Process) -> None:
        if process.stdout is None:  # pragma: no cover - start() always opens a pipe
            return
        buffer = bytearray()
        skipping = False  # inside an over-long line; drop bytes until its newline
        try:
            async for chunk in process.stdout:
                buffer.extend(chunk)
                while (newline := buffer.find(b"\n")) != -1:
                    line = bytes(buffer[:newline])
                    del buffer[: newline + 1]
                    if skipping:
                        skipping = False
                        continue
                    try:
                        await self._handle_line(line)
                    except Exception as exc:  # one bad line must never kill the reader
                        self._record(
                            "stdout_noise",
                            Incoming(
                                kind="invalid",
                                raw=line[:200].decode(errors="replace"),
                                problem=f"could not process line: {type(exc).__name__}",
                            ),
                        )
                if len(buffer) > MAX_LINE_BYTES:
                    self._record(
                        "stdout_noise",
                        Incoming(
                            kind="invalid",
                            raw=bytes(buffer[:200]).decode(errors="replace"),
                            problem=f"line longer than {MAX_LINE_BYTES} bytes",
                        ),
                    )
                    buffer.clear()
                    skipping = True
        except (anyio.BrokenResourceError, anyio.ClosedResourceError, OSError):
            pass
        if buffer.strip() and not skipping:
            self._record(
                "stdout_noise",
                Incoming(
                    kind="invalid",
                    raw=buffer.decode(errors="replace"),
                    problem="unterminated line at end of output",
                ),
            )
        with anyio.CancelScope(shield=True):
            await process.wait()
        self._closed_reason = f"server exited (exit code {process.returncode})"
        self._fail_pending(self._closed_reason)

    async def _handle_line(self, raw: bytes) -> None:
        text = raw.decode(errors="replace").rstrip("\r")
        if not text.strip():
            return
        message = jsonrpc.parse_line(text)
        if message.kind in ("response", "error"):
            pending = self._match(message)
            if pending is None:
                self._record("stray", message)
            else:
                pending.message = message
                pending.done.set()
        elif message.kind == "notification":
            self._record("notifications", message)
        elif message.kind == "request":
            self._record("server_requests", message)
            await self._answer_server_request(message)
        else:
            self._record("stdout_noise", message)

    def _match(self, message: Incoming) -> _Pending | None:
        if message.id is None:
            # "id": null = the server could not tell which request failed. With exactly one
            # request waiting it can only be that one; otherwise it stays a stray.
            waiting = [p for p in self._pending.values() if not p.done.is_set()]
            single = message.kind == "error" and len(waiting) == 1 and self.match_null_id
            return waiting[0] if single else None
        pending = self._pending.get(message.id)
        return None if pending is None or pending.done.is_set() else pending

    def _record(self, name: str, message: Incoming) -> None:
        records: list[Incoming] = getattr(self, name)
        if len(records) >= MAX_RECORDED:
            self.dropped[name] += 1
        else:
            records.append(replace(message, raw=clip(message.raw)))

    async def _answer_server_request(self, message: Incoming) -> None:
        if message.id is None:  # pragma: no cover - only requests reach here
            return
        if message.method == "ping":
            answer: dict[str, Any] = {"jsonrpc": "2.0", "id": message.id, "result": {}}
        else:
            answer = {
                "jsonrpc": "2.0",
                "id": message.id,
                "error": {
                    "code": METHOD_NOT_FOUND,
                    "message": "mcp-touchstone does not handle server-to-client requests",
                },
            }
        try:
            await self._write(jsonrpc.encode(answer))
        except TransportError:
            pass

    async def _read_stderr(self, process: Process) -> None:
        if process.stderr is None:  # pragma: no cover - start() always opens a pipe
            return
        try:
            async for chunk in process.stderr:
                self._stderr.extend(chunk)
                if len(self._stderr) > self.stderr_limit:
                    del self._stderr[: len(self._stderr) - self.stderr_limit]
        except (anyio.BrokenResourceError, anyio.ClosedResourceError, OSError):
            pass

    def _fail_pending(self, reason: str) -> None:
        for pending in self._pending.values():
            if not pending.done.is_set():
                pending.failure = reason
                pending.done.set()
