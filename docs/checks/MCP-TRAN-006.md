# MCP-TRAN-006: GET on the MCP endpoint is refused

> A GET on the MCP endpoint is refused.

| | |
|---|---|
| Suite | transport |
| Severity | medium |
| Applies to | modern servers, http |
| Runs | while connected |
| Spec | basic/transports/streamable-http#earlier-streamable-http-revisions |

## Why it matters

2026-07-28 removed the long-lived GET stream. A server that only speaks 2026-07-28 SHOULD
answer GET with 405 Method Not Allowed, so an older client fails fast instead of waiting on a
stream that will never carry anything. A dual-era server may answer with its 2025-11-25 rules
instead (for example 400 without a session), so any 4xx passes; a success does not.
