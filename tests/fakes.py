"""A scripted Connection for unit tests: no process, no network."""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any, Literal

from mcp_touchstone.transport import Reply

Answer = Reply | Exception | Callable[[dict[str, Any] | None], Reply | Exception]


def ok(result: Any) -> Reply:
    return Reply(id=0, result=result)


def err(code: int, message: str = "error", data: Any = None, status: int | None = None) -> Reply:
    error: dict[str, Any] = {"code": code, "message": message}
    if data is not None:
        error["data"] = data
    return Reply(id=0, error=error, http_status=status)


@dataclass
class Sent:
    method: str
    params: dict[str, Any] | None
    headers: dict[str, str]
    notification: bool = False


@dataclass
class FakeConnection:
    """Answers each method from ``script``; a list of answers is used in order."""

    script: dict[str, Answer | list[Answer]] = field(default_factory=dict)
    kind: Literal["stdio", "http"] = "stdio"
    calls: Counter[str] = field(default_factory=Counter)
    sent: list[Sent] = field(default_factory=list)
    closed: bool = False

    async def request(
        self,
        method: str,
        params: dict[str, Any] | None = None,
        *,
        timeout: float,
        headers: Mapping[str, str] | None = None,
    ) -> Reply:
        self.calls[method] += 1
        self.sent.append(Sent(method, params, dict(headers or {})))
        answer = self.script.get(method)
        if isinstance(answer, list):
            answer = answer.pop(0)
        if answer is None:
            return err(-32601, "Method not found")
        if callable(answer) and not isinstance(answer, Reply):
            answer = answer(params)
        if isinstance(answer, Exception):
            raise answer
        return answer

    async def notify(
        self,
        method: str,
        params: dict[str, Any] | None = None,
        *,
        headers: Mapping[str, str] | None = None,
    ) -> None:
        self.calls[method] += 1
        self.sent.append(Sent(method, params, dict(headers or {}), notification=True))

    async def aclose(self) -> None:
        self.closed = True

    def methods(self) -> list[str]:
        return [s.method for s in self.sent]
