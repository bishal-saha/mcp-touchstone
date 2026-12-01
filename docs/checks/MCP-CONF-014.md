# MCP-CONF-014: unknown prompt is refused with -32602

> Asking for a prompt that does not exist is answered with error -32602.

| | |
|---|---|
| Suite | conformance |
| Severity | medium |
| Applies to | legacy, modern servers, http, stdio |
| Runs | while connected |
| Spec | server/prompts#error-handling |

## Why it matters

Servers SHOULD answer -32602 (Invalid params) for an unknown prompt name. An empty prompt
instead would be sent to the model as if it were real.
