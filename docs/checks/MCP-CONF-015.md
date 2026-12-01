# MCP-CONF-015: error replies are well formed

> Error replies are well formed and use only defined MCP codes.

| | |
|---|---|
| Suite | conformance |
| Severity | high |
| Applies to | legacy, modern servers, http, stdio |
| Runs | after the connection is closed |
| Spec | basic/index#error-responses; basic/index#error-codes |

## Why it matters

An error MUST have an integer ``code`` and a string ``message``. The range -32020 to -32099 is
reserved for codes the MCP spec defines (today -32020, -32021, -32022); a server MUST NOT invent
codes there. 2026-07-28 servers MUST NOT send the retired codes -32002 (resource not found) and
-32042. Clients branch on these codes, so a wrong one sends them down the wrong path.
