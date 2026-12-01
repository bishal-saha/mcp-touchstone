from mcp_touchstone import __version__, protocol


def test_versions() -> None:
    assert protocol.LATEST_MODERN == "2026-07-28"
    assert protocol.LATEST_LEGACY == "2025-11-25"
    assert protocol.is_modern("2026-07-28")
    assert not protocol.is_modern("2025-11-25")


def test_modern_meta_has_required_keys() -> None:
    meta = protocol.modern_meta("2026-07-28")
    assert meta["io.modelcontextprotocol/protocolVersion"] == "2026-07-28"
    assert meta["io.modelcontextprotocol/clientCapabilities"] == {}
    assert meta["io.modelcontextprotocol/clientInfo"] == {
        "name": "mcp-touchstone",
        "version": __version__,
    }


def test_modern_error_codes() -> None:
    assert protocol.MODERN_ERROR_CODES == {-32020, -32021, -32022}
