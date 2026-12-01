# MCP-TRAN-002: Mcp-Method header must match the body

> A request whose ``Mcp-Method`` header differs from its body is rejected.

| | |
|---|---|
| Suite | transport |
| Severity | high |
| Applies to | modern servers, http |
| Runs | while connected |
| Spec | basic/transports/streamable-http#server-validation |

## Why it matters

Gateways and load balancers route, rate-limit and authorise on the ``Mcp-Method`` header
without reading the body. If the server then executes the body's method, a client can pass
one call through the gateway's policy and run another. The server MUST compare them and answer
400 with error -32020 (HeaderMismatch).
