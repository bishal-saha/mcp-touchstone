"""Connections to an MCP server: one interface, two transports (stdio and Streamable HTTP)."""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

from mcp_touchstone.jsonrpc import Incoming, RequestId

MAX_RECORDED = 1000  # per list of recorded messages; the rest are only counted
RAW_LIMIT = 64 * 1024  # characters of raw text kept per recorded message or reply


def clip(text: str, limit: int = RAW_LIMIT) -> str:
    return text if len(text) <= limit else text[:limit] + f"... [{len(text) - limit} more]"


class TransportError(Exception):
    """The server could not be reached, or stopped answering."""


class RequestTimeout(TransportError):
    """No reply arrived within the time limit."""


@dataclass
class Reply:
    """What came back for one request.

    ``result`` and ``error`` are exactly what the server sent (not validated). Over HTTP a request
    can also fail before JSON-RPC, so both may be ``None`` with only ``http_status`` set.
    """

    id: RequestId
    result: Any = None
    error: Any = None
    raw: str = ""
    notifications: list[Incoming] = field(default_factory=list)
    elapsed: float = 0.0
    http_status: int | None = None
    http_headers: dict[str, str] | None = None
    size: int = 0  # length of the reply as received, before ``raw`` was clipped

    @property
    def ok(self) -> bool:
        return self.error is None and self.result is not None


class Connection(Protocol):
    kind: Literal["stdio", "http"]
    calls: Counter[str]

    async def request(
        self,
        method: str,
        params: dict[str, Any] | None = None,
        *,
        timeout: float,
        headers: Mapping[str, str] | None = None,
    ) -> Reply: ...

    async def notify(
        self,
        method: str,
        params: dict[str, Any] | None = None,
        *,
        headers: Mapping[str, str] | None = None,
    ) -> None: ...

    async def aclose(self) -> None: ...
