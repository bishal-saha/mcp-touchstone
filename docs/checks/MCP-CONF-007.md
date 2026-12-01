# MCP-CONF-007: unknown method is answered with -32601

> A method the server does not have is answered with error -32601.

| | |
|---|---|
| Suite | conformance |
| Severity | high |
| Applies to | legacy, modern servers, http, stdio |
| Runs | while connected |
| Spec | basic/index#error-codes; basic/transports/streamable-http#protocol-version-header |

## Why it matters

JSON-RPC reserves -32601 (Method not found) for this. Clients use it to tell "not supported"
from "it worked". Over 2026-07-28 HTTP the status MUST also be 404, with the -32601 body so a
client can tell it apart from a 404 of a server that has no MCP endpoint at all.
