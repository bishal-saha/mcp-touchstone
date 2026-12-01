# MCP-CONF-012: invalid cursor is refused with -32602

> An invalid pagination cursor is refused with error -32602.

| | |
|---|---|
| Suite | conformance |
| Severity | medium |
| Applies to | legacy, modern servers, http, stdio |
| Runs | while connected |
| Spec | server/utilities/pagination#implementation-guidelines |

## Why it matters

Cursors are opaque tokens the server hands out. When a client sends one the server does not
recognise (stale, corrupted, from another server), the server SHOULD answer -32602 (Invalid
params). Silently returning the first page again makes clients loop or show duplicates.
