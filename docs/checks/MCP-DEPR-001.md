# MCP-DEPR-001: server supports the current protocol version

> The server speaks only the 2025-11-25 (or older) protocol.

| | |
|---|---|
| Suite | deprecation |
| Severity | info |
| Applies to | legacy servers, http, stdio |
| Runs | while connected |
| Spec | basic/versioning#backward-compatibility-with-initialization-based-versions |

## Why it matters

2026-07-28 replaced the ``initialize`` handshake with per-request metadata. Clients that only
speak the new protocol cannot use a legacy-only server at all. Reported only when
mcp-touchstone actually tried the modern protocol first (not with ``--profile legacy``).
