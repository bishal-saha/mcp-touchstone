"""Facts from the MCP specification that the rest of the code relies on.

Two eras exist (see the 2026-07-28 spec, "Versioning and Compatibility"):

* **modern** (2026-07-28 and later): no handshake. Every request carries its protocol version,
  client capabilities and client identity in ``params._meta``. Servers MUST answer
  ``server/discover``.
* **legacy** (2025-11-25 and earlier): an ``initialize`` handshake opens a session.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Any

from mcp_touchstone import __version__

MODERN_VERSIONS: tuple[str, ...] = ("2026-07-28",)
LEGACY_VERSIONS: tuple[str, ...] = ("2025-11-25", "2025-06-18", "2025-03-26")
LATEST_MODERN = MODERN_VERSIONS[0]
LATEST_LEGACY = LEGACY_VERSIONS[0]


class Era(StrEnum):
    MODERN = "modern"
    LEGACY = "legacy"


def is_modern(version: str) -> bool:
    return version in MODERN_VERSIONS


# JSON-RPC error codes
PARSE_ERROR = -32700
INVALID_REQUEST = -32600
METHOD_NOT_FOUND = -32601
INVALID_PARAMS = -32602
INTERNAL_ERROR = -32603

# MCP protocol errors, from the range the 2026-07-28 spec reserves (-32020 .. -32099)
HEADER_MISMATCH = -32020
MISSING_REQUIRED_CLIENT_CAPABILITY = -32021
UNSUPPORTED_PROTOCOL_VERSION = -32022
MODERN_ERROR_CODES = frozenset(
    {HEADER_MISMATCH, MISSING_REQUIRED_CLIENT_CAPABILITY, UNSUPPORTED_PROTOCOL_VERSION}
)

# Reserved _meta keys
META_PROTOCOL_VERSION = "io.modelcontextprotocol/protocolVersion"
META_CLIENT_INFO = "io.modelcontextprotocol/clientInfo"
META_CLIENT_CAPABILITIES = "io.modelcontextprotocol/clientCapabilities"

CLIENT_INFO: dict[str, str] = {"name": "mcp-touchstone", "version": __version__}


def modern_meta(version: str) -> dict[str, Any]:
    """The ``_meta`` every modern request must carry. Touchstone declares no client capabilities."""
    return {
        META_PROTOCOL_VERSION: version,
        META_CLIENT_CAPABILITIES: {},
        META_CLIENT_INFO: dict(CLIENT_INFO),
    }
