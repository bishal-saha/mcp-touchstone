# MCP-TRAN-009: server exits when stdin closes

> A stdio server exits when its stdin is closed.

| | |
|---|---|
| Suite | transport |
| Severity | medium |
| Applies to | legacy, modern servers, stdio |
| Runs | after the connection is closed |
| Spec | basic/transports/stdio#shutdown |

## Why it matters

Closing stdin is the only portable way to tell a stdio server to stop, and the spec says
servers SHOULD exit promptly when stdin reaches end-of-file. A server that needs a signal
lingers after every client disconnect, and on Windows (no signals) it may never stop.
