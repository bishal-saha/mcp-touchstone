# MCP-TRAN-003: MCP-Protocol-Version header is required

> A request without the ``MCP-Protocol-Version`` header is rejected.

| | |
|---|---|
| Suite | transport |
| Severity | high |
| Applies to | modern servers, http |
| Runs | while connected |
| Spec | basic/transports/streamable-http#server-validation |

## Why it matters

Every 2026-07-28 HTTP request MUST carry ``MCP-Protocol-Version``. Intermediaries use it to know
whether the other MCP headers were validated; a server that accepts requests without it lets
them trust unvalidated headers.
