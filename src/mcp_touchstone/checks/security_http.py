"""Security of the Streamable HTTP endpoint: Origin, authentication, OAuth metadata.

Every probe here is one ordinary, read-only request (``tools/list``, ``server/discover`` or
``ping``) sent with a header changed, or a GET of the server's own OAuth metadata. Nothing is
sent to any other host, and credentials given with ``--header`` are never sent to a metadata URL.
"""

from __future__ import annotations

import ipaddress
import json
import re
from typing import Any
from urllib.parse import urlsplit, urlunsplit

from mcp_touchstone.checks import Check, Context, Finding, NotApplicable, Severity, register
from mcp_touchstone.protocol import Era
from mcp_touchstone.transport.http import HttpConnection, HttpResult

HTTP_ONLY = frozenset({"http"})
FOREIGN_ORIGIN = "http://mcp-touchstone.invalid"
BAD_TOKEN = "Bearer mcp-touchstone-invalid-token"  # noqa: S105 - a deliberately wrong token
CREDENTIAL_HEADER = re.compile(r"auth|key|token|cookie|secret", re.IGNORECASE)
RESOURCE_METADATA = re.compile(r'resource_metadata\s*=\s*"([^"]+)"', re.IGNORECASE)
WELL_KNOWN = "/.well-known/oauth-protected-resource"


def is_loopback(url: str) -> bool:
    host = urlsplit(url).hostname or ""
    if host == "localhost" or host.endswith(".localhost"):
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _conn(ctx: Context) -> HttpConnection:
    conn = ctx.session.conn
    if not isinstance(conn, HttpConnection):  # pragma: no cover - transports=http
        raise NotApplicable("not an HTTP connection")
    return conn


def _has_credentials(conn: HttpConnection) -> bool:
    return any(CREDENTIAL_HEADER.search(name) for name in conn.headers)


def _bearer(conn: HttpConnection) -> bool:
    """True if the credentials given are a bearer token (OAuth style), not Basic or a key."""
    return any(
        name.lower() == "authorization" and value.strip().lower().startswith("bearer ")
        for name, value in conn.headers.items()
    )


def _authorization(conn: HttpConnection) -> bool:
    return any(name.lower() == "authorization" for name in conn.headers)


async def _probe(
    ctx: Context, *, headers: dict[str, str] | None = None, drop: tuple[str, ...] = ()
) -> HttpResult:
    """One harmless request the way the session would send it, with headers changed."""
    session = ctx.session
    if "tools" in session.negotiation.capabilities:
        method = "tools/list"
    else:
        method = "server/discover" if session.era is Era.MODERN else "ping"
    params, prepared = session.prepare(method)
    return await _conn(ctx).exchange(
        method, params, headers={**prepared, **(headers or {})}, drop=drop, timeout=session.timeout
    )


@register
class OriginValidated(Check):
    """A request from a foreign web page (``Origin`` header) is refused with 403.

    A web page in the user's browser can send requests to a local MCP server; with DNS
    rebinding it can even read the answers. The spec says servers MUST validate the ``Origin``
    header and MUST answer an invalid one with 403 Forbidden. mcp-touchstone sends one
    ``tools/list`` (or ``server/discover``) with ``Origin: http://mcp-touchstone.invalid``. An
    answer that carries out the request is high; a refusal with another status is low.
    """

    id = "MCP-SEC-006"
    owasp = ("MCP07",)
    title = "foreign Origin is refused with 403"
    suite = "security"
    severity = Severity.HIGH
    spec_ref = "basic/transports/streamable-http#security-and-endpoint"
    transports = HTTP_ONLY

    async def run(self, ctx: Context) -> list[Finding]:
        answer = await _probe(ctx, headers={"Origin": FOREIGN_ORIGIN})
        if answer.status == 403:
            return []
        if 200 <= answer.status < 300 and answer.json_result():
            # A browser page has no token: on a remote server that requires one, the risk is
            # smaller than on an open local server.
            conn = _conn(ctx)
            guarded = not is_loopback(conn.url) and _has_credentials(conn)
            return [
                self.finding(
                    f"a request with Origin {FOREIGN_ORIGIN} was carried out (HTTP "
                    f"{answer.status}); any web page could use this server",
                    severity=Severity.MEDIUM if guarded else Severity.HIGH,
                )
            ]
        return [
            self.finding(
                f"a foreign Origin got HTTP {answer.status}; the spec requires 403",
                severity=Severity.LOW,
            )
        ]


@register
class PublicServerAuthenticated(Check):
    """A server reachable beyond this machine asks for credentials.

    The spec makes authorization optional but says servers SHOULD authenticate all
    connections. mcp-touchstone reached this server without any credentials. On a loopback
    address that is normal (the check is skipped); anywhere else anyone who can reach the URL can
    use it: medium when some tool is not marked read-only, low otherwise.
    """

    id = "MCP-SEC-007"
    owasp = ("MCP07",)
    title = "a public server requires authentication"
    suite = "security"
    severity = Severity.MEDIUM
    spec_ref = "basic/transports/streamable-http#security-and-endpoint; basic/authorization"
    transports = HTTP_ONLY

    async def run(self, ctx: Context) -> list[Finding]:
        conn = _conn(ctx)
        if is_loopback(conn.url):
            raise NotApplicable("the server listens on this machine only")
        if _has_credentials(conn):
            raise NotApplicable("credentials were given with --header (see MCP-SEC-008)")
        writable = [
            t.get("name")
            for t in ctx.inventory.tools
            if not (
                isinstance(t.get("annotations"), dict)
                and t["annotations"].get("readOnlyHint") is True
            )
        ]
        if writable:
            names = ", ".join(map(str, writable[:5]))
            return [
                self.finding(
                    "the server answered without credentials, and these tools are not marked "
                    f"read-only: {names}",
                )
            ]
        return [self.finding("the server answered without credentials", severity=Severity.LOW)]


@register
class AuthenticationEnforced(Check):
    """Requests without credentials, or with a bad token, are refused with 401.

    Runs when credentials were given with ``--header Authorization: ...``. mcp-touchstone sends
    one ordinary request without them and one with a made-up bearer token. Invalid tokens MUST
    get 401 (spec, Token Handling), and a 401 carries a ``WWW-Authenticate: Bearer`` challenge
    so clients can find out how to log in. A made-up token that is accepted is critical: the
    server does not check tokens at all.
    """

    id = "MCP-SEC-008"
    owasp = ("MCP07",)
    title = "authentication is enforced"
    suite = "security"
    severity = Severity.HIGH
    spec_ref = "basic/authorization#token-handling"
    transports = HTTP_ONLY

    async def run(self, ctx: Context) -> list[Finding]:
        conn = _conn(ctx)
        if not _authorization(conn):
            raise NotApplicable("no Authorization header given (--header)")
        findings: list[Finding] = []
        missing = await _probe(ctx, drop=("authorization",))
        if 200 <= missing.status < 300 and missing.json_result():
            findings.append(
                self.finding(
                    "a request without credentials was carried out: the token is not required",
                    severity=Severity.MEDIUM,
                )
            )
        elif (
            missing.status == 401
            and _bearer(conn)
            and not re.match(
                r"\s*bearer\b", missing.headers.get("www-authenticate", ""), re.IGNORECASE
            )
        ):
            findings.append(
                self.finding(
                    "a 401 without a WWW-Authenticate: Bearer challenge",
                    evidence=missing.headers.get("www-authenticate", "(no header)"),
                    severity=Severity.MEDIUM,
                )
            )
        bad = await _probe(ctx, headers={"Authorization": BAD_TOKEN}, drop=("authorization",))
        if 200 <= bad.status < 300 and bad.json_result():
            findings.append(
                self.finding(
                    "a made-up bearer token was accepted: tokens are not validated",
                    severity=Severity.CRITICAL,
                )
            )
        elif bad.status >= 500:
            findings.append(
                self.finding(f"a bad token got HTTP {bad.status}", severity=Severity.MEDIUM)
            )
        elif bad.status != 401:
            findings.append(
                self.finding(
                    f"a bad token got HTTP {bad.status}; invalid tokens MUST get 401",
                    severity=Severity.LOW,
                )
            )
        return findings


def metadata_urls(server_url: str) -> list[str]:
    """The well-known Protected Resource Metadata URLs, in the order clients try them."""
    parts = urlsplit(server_url)
    path = parts.path.rstrip("/")
    urls = []
    if path:
        urls.append(urlunsplit((parts.scheme, parts.netloc, WELL_KNOWN + path, "", "")))
    urls.append(urlunsplit((parts.scheme, parts.netloc, WELL_KNOWN, "", "")))
    return urls


def _same_origin(a: str, b: str) -> bool:
    pa, pb = urlsplit(a), urlsplit(b)
    return (pa.scheme, pa.netloc) == (pb.scheme, pb.netloc)


@register
class ProtectedResourceMetadata(Check):
    """OAuth Protected Resource Metadata can be found and makes sense.

    Runs when a request without credentials gets 401 with a ``Bearer`` challenge (API keys and
    Basic auth are skipped: MCP authorization is optional). Clients find the authorization server
    through Protected Resource Metadata (RFC 9728): the ``resource_metadata`` URL in the
    ``WWW-Authenticate`` challenge, or the well-known URI. Servers MUST offer one of them, and
    the document MUST list at least one ``authorization_servers`` entry (high when missing). Its
    ``resource`` should identify this server: clients reject a mismatch, so login fails
    (medium). Off this machine, every URL in it must be https (high). Only the server's own
    origin is fetched, without the credentials.
    """

    id = "MCP-SEC-009"
    owasp = ("MCP07",)
    title = "OAuth protected-resource metadata is discoverable and coherent"
    suite = "security"
    severity = Severity.HIGH
    spec_ref = "basic/authorization/authorization-server-discovery; RFC 9728"
    transports = HTTP_ONLY

    async def run(self, ctx: Context) -> list[Finding]:
        conn = _conn(ctx)
        credentials = tuple(h for h in conn.headers if CREDENTIAL_HEADER.search(h))
        challenge = await _probe(ctx, drop=credentials)
        if challenge.status != 401:
            raise NotApplicable(
                f"a request without credentials got HTTP {challenge.status}, not 401"
            )
        header = challenge.headers.get("www-authenticate", "")
        if not re.search(r"\bbearer\b", header, re.IGNORECASE) and not RESOURCE_METADATA.search(
            header
        ):
            # An API key or Basic auth: MCP authorization is optional, and its metadata rules only
            # apply to OAuth bearer tokens.
            raise NotApplicable("the 401 has no Bearer challenge: not OAuth authorization")
        if match := RESOURCE_METADATA.search(header):
            candidates = [match.group(1)]
        else:
            candidates = metadata_urls(conn.url)
        if not _same_origin(candidates[0], conn.url):
            raise NotApplicable(f"metadata is on another origin ({candidates[0]}); not fetched")
        document: Any = None
        found_at = ""
        for url in candidates:
            answer = await conn.fetch(url, timeout=ctx.session.timeout)
            if answer.status == 200:
                try:
                    document = json.loads(answer.body)
                except ValueError:
                    return [self.finding(f"{url} is not JSON")]
                found_at = url
                break
        if not isinstance(document, dict):
            tried = ", ".join(candidates)
            return [
                self.finding(
                    "no Protected Resource Metadata: no resource_metadata in the challenge and "
                    "nothing at the well-known URI",
                    evidence=f"tried {tried}",
                )
            ]
        return self._judge(document, found_at, conn.url)

    def _judge(self, document: dict[str, Any], found_at: str, server_url: str) -> list[Finding]:
        findings: list[Finding] = []
        servers = document.get("authorization_servers")
        if not (isinstance(servers, list) and servers and all(isinstance(s, str) for s in servers)):
            findings.append(
                self.finding("the metadata lists no authorization_servers", evidence=found_at)
            )
            servers = []
        resource = document.get("resource")
        if not isinstance(resource, str) or resource.rstrip("/") != server_url.rstrip("/"):
            findings.append(
                self.finding(
                    "the metadata's resource is not this server's URL; clients will reject it",
                    evidence=f"resource {resource!r}, server {server_url}",
                    severity=Severity.MEDIUM,
                )
            )
        if not is_loopback(server_url):
            plain = [u for u in [server_url, *servers] if not u.startswith("https://")]
            if plain:
                findings.append(
                    self.finding("OAuth URLs must use https", evidence=", ".join(plain))
                )
        return findings
