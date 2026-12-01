# MCP-TRAN-005: Mcp-Name header must match the body

> A request whose ``Mcp-Name`` header differs from the body's name or URI is rejected.

| | |
|---|---|
| Suite | transport |
| Severity | high |
| Applies to | modern servers, http |
| Runs | while connected |
| Spec | basic/transports/streamable-http#server-validation |

## Why it matters

``Mcp-Name`` mirrors which tool, prompt or resource a request targets, so gateways can apply
per-tool policy. The server MUST reject a mismatch with 400 and -32020. mcp-touchstone tests it
with ``prompts/get`` or ``resources/read`` (never ``tools/call``, which could change data).
