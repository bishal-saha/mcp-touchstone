# MCP-SCHM-003: tool names use the recommended format

> Tool names use only letters, digits, ``_``, ``-`` and ``.``, 1 to 128 characters.

| | |
|---|---|
| Suite | schema |
| Severity | medium |
| Applies to | legacy, modern servers, http, stdio |
| Runs | while connected |
| Spec | server/tools#tool-names |

## Why it matters

The spec says tool names SHOULD follow this format and SHOULD NOT contain spaces or other
special characters. Clients, gateways and model APIs often enforce something similar; a name
outside it gets rejected, renamed or rewritten by the client, and the model then calls a name
the server does not know.
