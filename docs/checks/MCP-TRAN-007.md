# MCP-TRAN-007: no Mcp-Session-Id from a modern server

> A 2026-07-28 server does not hand out session ids.

| | |
|---|---|
| Suite | transport |
| Severity | medium |
| Applies to | modern servers, http |
| Runs | after the connection is closed |
| Spec | basic/transports/streamable-http#earlier-streamable-http-revisions |

## Why it matters

Sessions (``Mcp-Session-Id``) were removed in 2026-07-28: every request stands alone. A modern
server SHOULD neither mint nor echo session ids; clients that see one may wrongly pin
themselves to one server instance.
