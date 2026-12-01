# MCP-TRAN-004: MCP-Protocol-Version header must match _meta

> A request whose version header differs from the version in ``_meta`` is rejected.

| | |
|---|---|
| Suite | transport |
| Severity | high |
| Applies to | modern servers, http |
| Runs | while connected |
| Spec | basic/transports/streamable-http#server-validation |

## Why it matters

The ``MCP-Protocol-Version`` header MUST equal ``_meta``'s protocol version; otherwise the
server MUST answer 400 with -32020. Without this, a proxy and the server can disagree about
which protocol rules apply to the same request.
