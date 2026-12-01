"""Find out which era of MCP a server speaks, then talk to it in that era.

The rules follow the 2026-07-28 spec ("Versioning and Compatibility" and the transport pages):

1. Ask ``server/discover`` at the newest modern version, with the version in ``_meta``.
2. A discover result naming a modern version → **modern**.
3. Error ``-32022`` (unsupported version) naming a modern version → modern; retry at that version.
   It must **not** fall back to ``initialize``.
4. Any other modern error (``-32020``, ``-32021``) → the server is modern but refused us: stop.
5. Anything else (another error, an HTTP 4xx without a modern error, a timeout) → **legacy**:
   ``initialize`` and then ``notifications/initialized``.

Every decision is written to ``Negotiation.evidence`` in plain words so the report can show *why*
the era was chosen.
"""

from __future__ import annotations

import base64
from collections import Counter
from dataclasses import dataclass, field
from typing import Any, Literal

from mcp_touchstone import protocol
from mcp_touchstone.protocol import Era
from mcp_touchstone.transport import Connection, Reply, RequestTimeout, TransportError
from mcp_touchstone.transport.http import HttpConnection

Profile = Literal["auto", "modern", "legacy"]

# Methods whose HTTP request carries an Mcp-Name header, and the param it comes from.
NAME_PARAM = {"tools/call": "name", "prompts/get": "name", "resources/read": "uri"}
_SENTINEL_PREFIX, _SENTINEL_SUFFIX = "=?base64?", "?="


@dataclass
class Exchange:
    """One request a session sent and what came back (``reply`` is None if the transport failed)."""

    method: str
    params: dict[str, Any] | None
    reply: Reply | None
    error: str | None = None
    probe: bool = False


_DEFAULT: Any = object()  # marker: "use the normal _meta"


@dataclass
class Negotiation:
    era: Era
    version: str
    capabilities: dict[str, Any] = field(default_factory=dict)
    server_info: dict[str, Any] | None = None
    instructions: str | None = None
    discover_result: dict[str, Any] | None = None
    initialize_result: dict[str, Any] | None = None
    evidence: list[str] = field(default_factory=list)
    probed_modern: bool = False  # True when server/discover was tried (not with --profile legacy)


class UnsafeCallError(PermissionError):
    """A call that could change data on the server was refused (safe mode)."""


# Methods that can make a server act, not just describe itself. Phase 1 never sends them; later
# phases allow them only for read-only tools or inside the sandbox (design §5.3).
UNSAFE_METHODS = frozenset({"tools/call"})


Mode = Literal["safe", "sandbox"]


@dataclass(frozen=True)
class ToolPolicy:
    """Which tools mcp-touchstone may call (design §5.3).

    * ``safe`` (default): tools that say ``readOnlyHint: true``, plus the ones named with
      ``--allow-tool``. ``readOnlyHint`` is the server's own claim, so this protects against
      honest mistakes, not against a lying server: use ``sandbox`` for servers you do not trust.
    * ``sandbox``: every tool, but only for a stdio server running inside the Docker sandbox.
    * ``owner`` (``--i-own-this-server``): every tool of an HTTP server you own.
    """

    mode: Mode = "safe"
    allow: frozenset[str] = frozenset()
    owner: bool = False

    def allowed(self, tools: list[dict[str, Any]], transport: str) -> frozenset[str]:
        names = {t["name"] for t in tools if isinstance(t.get("name"), str)}
        if (self.mode == "sandbox" and transport == "stdio") or (
            self.owner and transport == "http"
        ):
            return frozenset(names)
        read_only = {
            t["name"]
            for t in tools
            if isinstance(t.get("name"), str)
            and isinstance(t.get("annotations"), dict)
            and t["annotations"].get("readOnlyHint") is True
        }
        return frozenset(read_only | (self.allow & names))


class NegotiationError(Exception):
    """No era could be agreed. ``evidence`` says what was tried."""

    def __init__(self, message: str, evidence: list[str]) -> None:
        super().__init__(message)
        self.evidence = evidence


def encode_header_value(value: str) -> str:
    """Encode a value for an MCP HTTP header (spec: Streamable HTTP, "Value Encoding")."""
    plain = all(c == "\t" or 0x20 <= ord(c) <= 0x7E for c in value)
    looks_encoded = value.startswith(_SENTINEL_PREFIX) and value.endswith(_SENTINEL_SUFFIX)
    if plain and value == value.strip() and not looks_encoded:
        return value
    return _SENTINEL_PREFIX + base64.b64encode(value.encode()).decode() + _SENTINEL_SUFFIX


def modern_headers(method: str, params: dict[str, Any] | None, version: str) -> dict[str, str]:
    headers = {"MCP-Protocol-Version": version, "Mcp-Method": method}
    name_param = NAME_PARAM.get(method)
    if name_param is not None and params is not None:
        value = params.get(name_param)
        if isinstance(value, str):
            headers["Mcp-Name"] = encode_header_value(value)
    return headers


def describe(reply: Reply) -> str:
    """One line for the evidence list, e.g. ``HTTP 400, error -32601 "Method not found"``."""
    parts = [f"HTTP {reply.http_status}"] if reply.http_status is not None else []
    if isinstance(reply.error, dict):
        parts.append(f"error {reply.error.get('code')} {reply.error.get('message')!r}")
    elif reply.result is not None:
        parts.append("a result")
    else:
        parts.append("no JSON-RPC answer")
    return ", ".join(parts)


class Session:
    """A connection plus the agreed era. ``call`` adds what that era needs to every request."""

    def __init__(
        self,
        conn: Connection,
        negotiation: Negotiation,
        *,
        timeout: float,
        allow_unsafe: bool = False,
    ) -> None:
        self.conn = conn
        self.negotiation = negotiation
        self.timeout = timeout
        self.allow_unsafe = allow_unsafe
        self.history: list[Exchange] = []
        self.allowed_tools: frozenset[str] = frozenset()  # set from the ToolPolicy after listing
        self.tool_calls: Counter[str] = Counter()  # tool name -> inputs sent

    @property
    def era(self) -> Era:
        return self.negotiation.era

    async def call(
        self, method: str, params: dict[str, Any] | None = None, *, timeout: float | None = None
    ) -> Reply:
        """Send a request the way the agreed era expects it."""
        self._refuse_unsafe(method, params)
        params, headers = self._prepare(method, params, self.negotiation.version)
        return await self._send(method, params, headers, timeout, probe=False)

    async def probe(
        self,
        method: str,
        params: dict[str, Any] | None = None,
        *,
        version: str | None = None,
        meta: dict[str, Any] | None = _DEFAULT,
        headers: dict[str, str] | None = None,
        timeout: float | None = None,
    ) -> Reply:
        """Send a deliberately unusual request for a check.

        ``version`` changes the protocol version in ``_meta`` (and the HTTP header); ``meta``
        replaces ``_meta`` entirely (``None`` sends none); ``headers`` replace the computed HTTP
        headers. Unsafe methods are refused exactly as in ``call``.
        """
        self._refuse_unsafe(method, params)
        prepared, computed = self._prepare(method, params, version or self.negotiation.version)
        if meta is not _DEFAULT:
            prepared = {k: v for k, v in (prepared or {}).items() if k != "_meta"}
            if meta is not None:
                prepared["_meta"] = meta
            prepared = prepared or None
        return await self._send(
            method, prepared, headers if headers is not None else computed, timeout, probe=True
        )

    def prepare(
        self, method: str, params: dict[str, Any] | None = None
    ) -> tuple[dict[str, Any] | None, dict[str, str]]:
        """The params and HTTP headers ``call`` would send (for checks that talk to the
        connection directly, such as long-lived streams)."""
        return self._prepare(method, params, self.negotiation.version)

    def _refuse_unsafe(self, method: str, params: dict[str, Any] | None = None) -> None:
        if method not in UNSAFE_METHODS or self.allow_unsafe:
            return
        name = (params or {}).get("name")
        if not isinstance(name, str) or name not in self.allowed_tools:
            raise UnsafeCallError(f"{method} {name!r} is not allowed by the tool policy")

    def _prepare(
        self, method: str, params: dict[str, Any] | None, version: str
    ) -> tuple[dict[str, Any] | None, dict[str, str]]:
        headers: dict[str, str] = {}
        if self.era is Era.MODERN:
            params = dict(params or {})
            params["_meta"] = {**protocol.modern_meta(version), **(params.get("_meta") or {})}
            if self.conn.kind == "http":
                headers = modern_headers(method, params, version)
        elif self.conn.kind == "http":
            headers = {"MCP-Protocol-Version": version}
        return params, headers

    async def _send(
        self,
        method: str,
        params: dict[str, Any] | None,
        headers: dict[str, str],
        timeout: float | None,
        *,
        probe: bool,
    ) -> Reply:
        self._count_tool_call(method, params)
        try:
            reply = await self.conn.request(
                method, params, timeout=timeout or self.timeout, headers=headers or None
            )
        except TransportError as exc:
            self.history.append(Exchange(method, params, None, str(exc), probe))
            raise
        self.history.append(Exchange(method, params, reply, None, probe))
        return reply

    def _count_tool_call(self, method: str, params: dict[str, Any] | None) -> None:
        name = (params or {}).get("name")
        if method in UNSAFE_METHODS and isinstance(name, str):
            self.tool_calls[name] += 1

    async def aclose(self) -> None:
        await self.conn.aclose()


async def negotiate(
    conn: Connection, *, profile: Profile = "auto", timeout: float = 10.0
) -> Session:
    evidence: list[str] = []
    if profile != "legacy":
        trail: list[Exchange] = []
        modern = await _try_modern(conn, timeout, evidence, trail)
        if modern is not None:
            if isinstance(conn, HttpConnection):
                conn.track_sessions = False
                conn.session_id = None
            session = Session(conn, modern, timeout=timeout)
            session.history.extend(trail)  # checks see the discover replies too
            return session
        if profile == "modern":
            raise NegotiationError("the server does not speak a modern MCP version", evidence)
    legacy = await _initialize(conn, timeout, evidence)
    legacy.probed_modern = profile != "legacy"
    return Session(conn, legacy, timeout=timeout)


async def _discover(conn: Connection, version: str, timeout: float) -> Reply:
    params = {"_meta": protocol.modern_meta(version)}
    headers = modern_headers("server/discover", params, version) if conn.kind == "http" else None
    return await conn.request("server/discover", params, timeout=timeout, headers=headers)


async def _try_modern(
    conn: Connection, timeout: float, evidence: list[str], trail: list[Exchange]
) -> Negotiation | None:
    version = protocol.LATEST_MODERN
    tried: set[str] = set()
    while version not in tried:
        tried.add(version)
        try:
            reply = await _discover(conn, version, timeout)
            trail.append(
                Exchange("server/discover", {"_meta": protocol.modern_meta(version)}, reply)
            )
        except RequestTimeout:
            evidence.append(
                f"server/discover at {version}: no reply within {timeout:g} s, so the server is "
                "treated as legacy"
            )
            return None
        except TransportError as exc:
            evidence.append(f"server/discover at {version}: {exc}")
            raise NegotiationError(
                f"the connection failed during server/discover: {exc}", evidence
            ) from exc

        if reply.ok and isinstance(reply.result, dict):
            return _modern_from_discover(reply.result, version, evidence)

        error = reply.error if isinstance(reply.error, dict) else {}
        code = error.get("code")
        if code == protocol.UNSUPPORTED_PROTOCOL_VERSION:
            data = error.get("data") if isinstance(error.get("data"), dict) else {}
            supported = data.get("supported") if isinstance(data, dict) else None
            listed = [v for v in supported or [] if isinstance(v, str)]
            mutual = [v for v in protocol.MODERN_VERSIONS if v in listed]
            evidence.append(
                f"server/discover at {version}: -32022 unsupported version, "
                f"server supports {listed}"
            )
            if not mutual:
                evidence.append(
                    "no modern version in that list, so the server is treated as legacy"
                )
                return None
            version = mutual[0]
            continue
        if code in protocol.MODERN_ERROR_CODES:
            evidence.append(f"server/discover at {version}: {describe(reply)}")
            raise NegotiationError(
                f"the server speaks modern MCP but rejected server/discover with error {code}",
                evidence,
            )
        evidence.append(
            f"server/discover at {version}: {describe(reply)}; not a modern answer, so falling "
            "back to initialize"
        )
        return None

    raise NegotiationError("the server rejected every modern version it advertised", evidence)


def _modern_from_discover(
    result: dict[str, Any], version: str, evidence: list[str]
) -> Negotiation | None:
    supported = result.get("supportedVersions")
    if isinstance(supported, list):
        listed = [v for v in supported if isinstance(v, str)]
        mutual = [v for v in protocol.MODERN_VERSIONS if v in listed]
        if not mutual:
            evidence.append(
                f"server/discover lists only {listed}: no modern version, so the "
                "server is treated as legacy"
            )
            return None
        if version not in mutual:
            version = mutual[0]
    else:
        evidence.append(f"server/discover result has no supportedVersions list; assuming {version}")
    evidence.append(f"server/discover answered, so the server is modern; using {version}")
    meta = result.get("_meta")
    server_info = meta.get("io.modelcontextprotocol/serverInfo") if isinstance(meta, dict) else None
    capabilities = result.get("capabilities")
    instructions = result.get("instructions")
    return Negotiation(
        era=Era.MODERN,
        version=version,
        capabilities=capabilities if isinstance(capabilities, dict) else {},
        server_info=server_info if isinstance(server_info, dict) else None,
        instructions=instructions if isinstance(instructions, str) else None,
        discover_result=result,
        evidence=evidence,
    )


async def _initialize(conn: Connection, timeout: float, evidence: list[str]) -> Negotiation:
    params = {
        "protocolVersion": protocol.LATEST_LEGACY,
        "capabilities": {},
        "clientInfo": dict(protocol.CLIENT_INFO),
    }
    try:
        reply = await conn.request("initialize", params, timeout=timeout)
    except RequestTimeout:
        evidence.append(f"initialize: no reply within {timeout:g} s")
        raise NegotiationError(
            "the server answered neither server/discover nor initialize", evidence
        ) from None
    except TransportError as exc:
        evidence.append(f"initialize: {exc}")
        raise NegotiationError(f"the connection failed during initialize: {exc}", evidence) from exc

    result = reply.result if reply.ok and isinstance(reply.result, dict) else None
    version = result.get("protocolVersion") if result is not None else None
    if result is None or not isinstance(version, str):
        evidence.append(f"initialize: {describe(reply)}")
        raise NegotiationError("the initialize handshake failed", evidence)
    if version not in protocol.LEGACY_VERSIONS:
        evidence.append(
            f"initialize: the server chose version {version}, which mcp-touchstone "
            "does not know; continuing with legacy rules"
        )
    headers = {"MCP-Protocol-Version": version} if conn.kind == "http" else None
    await conn.notify("notifications/initialized", headers=headers)
    evidence.append(f"initialize answered with protocolVersion {version}, so the server is legacy")

    capabilities = result.get("capabilities")
    server_info = result.get("serverInfo")
    instructions = result.get("instructions")
    return Negotiation(
        era=Era.LEGACY,
        version=version,
        capabilities=capabilities if isinstance(capabilities, dict) else {},
        server_info=server_info if isinstance(server_info, dict) else None,
        instructions=instructions if isinstance(instructions, str) else None,
        initialize_result=result,
        evidence=evidence,
    )
