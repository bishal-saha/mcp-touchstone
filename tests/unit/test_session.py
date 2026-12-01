from typing import Any

import pytest

from mcp_touchstone import protocol
from mcp_touchstone.protocol import Era
from mcp_touchstone.session import NegotiationError, encode_header_value, negotiate
from mcp_touchstone.transport import Reply, RequestTimeout, TransportError
from tests.fakes import FakeConnection, err, ok

pytestmark = pytest.mark.anyio

MODERN = "2026-07-28"
LEGACY = "2025-11-25"


def discover_result(versions: list[str] | None = None) -> dict[str, Any]:
    return {
        "resultType": "complete",
        "ttlMs": 0,
        "cacheScope": "public",
        "supportedVersions": versions or [MODERN],
        "capabilities": {"tools": {}},
        "instructions": "Weather tools.",
        "_meta": {"io.modelcontextprotocol/serverInfo": {"name": "w", "version": "2"}},
    }


INIT = {"protocolVersion": LEGACY, "capabilities": {"prompts": {}}, "serverInfo": {"name": "old"}}


async def test_discover_answer_means_modern() -> None:
    conn = FakeConnection({"server/discover": ok(discover_result())})
    session = await negotiate(conn)
    n = session.negotiation
    assert (n.era, n.version) == (Era.MODERN, MODERN)
    assert n.capabilities == {"tools": {}}
    assert n.server_info == {"name": "w", "version": "2"}
    assert n.instructions == "Weather tools."
    assert conn.methods() == ["server/discover"]
    assert conn.sent[0].params == {"_meta": protocol.modern_meta(MODERN)}
    assert any("modern" in line for line in n.evidence)


async def test_unsupported_version_with_modern_list_retries_and_stays_modern(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(protocol, "MODERN_VERSIONS", ("2027-01-01", MODERN))
    monkeypatch.setattr(protocol, "LATEST_MODERN", "2027-01-01")
    data = {"supported": [MODERN, LEGACY], "requested": "2027-01-01"}
    conn = FakeConnection(
        {"server/discover": [err(-32022, "Unsupported", data), ok(discover_result())]}
    )
    session = await negotiate(conn)
    assert (session.negotiation.era, session.negotiation.version) == (Era.MODERN, MODERN)
    versions = [s.params["_meta"][protocol.META_PROTOCOL_VERSION] for s in conn.sent if s.params]
    assert versions == ["2027-01-01", MODERN]
    assert "initialize" not in conn.methods()


async def test_unsupported_version_with_only_legacy_versions_falls_back() -> None:
    data = {"supported": [LEGACY], "requested": MODERN}
    conn = FakeConnection(
        {"server/discover": err(-32022, "Unsupported", data), "initialize": ok(INIT)}
    )
    session = await negotiate(conn)
    assert session.negotiation.era == Era.LEGACY


@pytest.mark.parametrize("code", [-32601, -32602, -32600, -32000])
async def test_other_errors_fall_back_to_initialize(code: int) -> None:
    conn = FakeConnection({"server/discover": err(code), "initialize": ok(INIT)})
    session = await negotiate(conn)
    n = session.negotiation
    assert (n.era, n.version) == (Era.LEGACY, LEGACY)
    assert n.capabilities == {"prompts": {}}
    assert n.server_info == {"name": "old"}
    assert conn.methods() == ["server/discover", "initialize", "notifications/initialized"]
    init = conn.sent[1].params
    assert init is not None
    assert init["protocolVersion"] == LEGACY
    assert init["clientInfo"]["name"] == "mcp-touchstone"


async def test_timeout_falls_back_to_initialize() -> None:
    conn = FakeConnection({"server/discover": RequestTimeout("slow"), "initialize": ok(INIT)})
    session = await negotiate(conn)
    assert session.negotiation.era == Era.LEGACY
    assert any("no reply" in line for line in session.negotiation.evidence)


async def test_http_400_without_modern_error_falls_back() -> None:
    rejected = Reply(id=0, http_status=400)  # 400 with an empty body: not a modern error
    conn = FakeConnection({"server/discover": rejected, "initialize": ok(INIT)}, kind="http")
    session = await negotiate(conn)
    assert session.negotiation.era == Era.LEGACY
    assert any("HTTP 400" in line for line in session.negotiation.evidence)


async def test_discover_listing_only_legacy_versions_falls_back() -> None:
    conn = FakeConnection(
        {"server/discover": ok(discover_result([LEGACY])), "initialize": ok(INIT)}
    )
    session = await negotiate(conn)
    assert session.negotiation.era == Era.LEGACY


async def test_other_modern_error_is_not_a_fallback() -> None:
    conn = FakeConnection(
        {"server/discover": err(-32020, "Header mismatch"), "initialize": ok(INIT)}
    )
    with pytest.raises(NegotiationError) as info:
        await negotiate(conn)
    assert "initialize" not in conn.methods()
    assert info.value.evidence


async def test_initialize_failure_raises_with_evidence() -> None:
    conn = FakeConnection({"server/discover": err(-32601), "initialize": err(-32603, "boom")})
    with pytest.raises(NegotiationError) as info:
        await negotiate(conn)
    assert len(info.value.evidence) >= 2


async def test_initialize_timeout_raises() -> None:
    conn = FakeConnection(
        {"server/discover": RequestTimeout("slow"), "initialize": RequestTimeout("slow")}
    )
    with pytest.raises(NegotiationError):
        await negotiate(conn)


async def test_server_dying_on_discover_raises() -> None:
    conn = FakeConnection({"server/discover": TransportError("server exited (exit code 1)")})
    with pytest.raises(NegotiationError) as info:
        await negotiate(conn)
    assert "exited" in str(info.value)


async def test_profile_modern_never_falls_back() -> None:
    conn = FakeConnection({"server/discover": err(-32601), "initialize": ok(INIT)})
    with pytest.raises(NegotiationError):
        await negotiate(conn, profile="modern")
    assert "initialize" not in conn.methods()


async def test_profile_legacy_skips_discover() -> None:
    conn = FakeConnection({"initialize": ok(INIT)})
    session = await negotiate(conn, profile="legacy")
    assert session.negotiation.era == Era.LEGACY
    assert "server/discover" not in conn.methods()


async def test_modern_call_adds_meta_and_http_headers() -> None:
    conn = FakeConnection(
        {"server/discover": ok(discover_result()), "prompts/get": ok({})}, kind="http"
    )
    session = await negotiate(conn)
    await session.call("prompts/get", {"name": "get_weather", "arguments": {}})
    sent = conn.sent[-1]
    assert sent.params is not None
    assert sent.params["_meta"][protocol.META_PROTOCOL_VERSION] == MODERN
    assert sent.params["name"] == "get_weather"
    assert sent.headers == {
        "MCP-Protocol-Version": MODERN,
        "Mcp-Method": "prompts/get",
        "Mcp-Name": "get_weather",
    }


async def test_mcp_name_only_on_named_methods() -> None:
    conn = FakeConnection(
        {"server/discover": ok(discover_result()), "tools/list": ok({})}, kind="http"
    )
    session = await negotiate(conn)
    await session.call("tools/list")
    assert "Mcp-Name" not in conn.sent[-1].headers
    assert conn.sent[0].headers["Mcp-Method"] == "server/discover"


async def test_resources_read_uses_uri_for_mcp_name() -> None:
    conn = FakeConnection(
        {"server/discover": ok(discover_result()), "resources/read": ok({})}, kind="http"
    )
    session = await negotiate(conn)
    await session.call("resources/read", {"uri": "file:///a.txt"})
    assert conn.sent[-1].headers["Mcp-Name"] == "file:///a.txt"


async def test_stdio_calls_have_no_headers() -> None:
    conn = FakeConnection({"server/discover": ok(discover_result()), "tools/list": ok({})})
    session = await negotiate(conn)
    await session.call("tools/list")
    assert conn.sent[-1].headers == {}


async def test_legacy_call_keeps_params_and_sends_version_header_over_http() -> None:
    conn = FakeConnection({"initialize": ok(INIT), "tools/list": ok({})}, kind="http")
    session = await negotiate(conn, profile="legacy")
    await session.call("tools/list")
    sent = conn.sent[-1]
    assert sent.params is None
    assert sent.headers == {"MCP-Protocol-Version": LEGACY}
    assert "MCP-Protocol-Version" not in conn.sent[0].headers  # not on initialize itself


@pytest.mark.parametrize(
    ("value", "encoded"),
    [
        ("us-west1", "us-west1"),
        ("Hello, 世界", "=?base64?SGVsbG8sIOS4lueVjA==?="),
        (" padded ", "=?base64?IHBhZGRlZCA=?="),
        ("line1\nline2", "=?base64?bGluZTEKbGluZTI=?="),
        ("=?base64?literal?=", "=?base64?PT9iYXNlNjQ/bGl0ZXJhbD89?="),
    ],
)
def test_header_value_encoding_matches_spec_examples(value: str, encoded: str) -> None:
    assert encode_header_value(value) == encoded


async def test_aclose_closes_connection() -> None:
    conn = FakeConnection({"server/discover": ok(discover_result())})
    session = await negotiate(conn)
    await session.aclose()
    assert conn.closed
