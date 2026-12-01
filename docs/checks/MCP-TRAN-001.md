# MCP-TRAN-001: stdout carries only MCP messages

> stdout must carry MCP messages only.

| | |
|---|---|
| Suite | transport |
| Severity | high |
| Applies to | legacy, modern servers, stdio |
| Runs | while connected |
| Spec | basic/transports/stdio |

## Why it matters

The stdio spec says the server MUST NOT write anything to stdout that is not a valid MCP
message. A log line on stdout is the most common way a stdio server breaks its client: the
client tries to parse it as JSON-RPC and either fails or drops the connection. Logs belong on
stderr.
