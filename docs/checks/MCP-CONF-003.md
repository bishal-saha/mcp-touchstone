# MCP-CONF-003: every result carries resultType

> Every result carries ``resultType``.

| | |
|---|---|
| Suite | conformance |
| Severity | high |
| Applies to | modern servers, http, stdio |
| Runs | after the connection is closed |
| Spec | basic/index#responses; schema Result |

## Why it matters

Since 2026-07-28 a result can be final (``"complete"``) or ask the client for more input
(``"input_required"``). Servers MUST say which in ``resultType`` on every result; a client that
cannot tell the two apart may treat a question as an answer. This check looks at every result
the run received.
