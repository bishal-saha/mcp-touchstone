# MCP-ROB-002: tools survive and reject bad input

> Tools survive bad and unusual arguments, and reject invalid ones.

| | |
|---|---|
| Suite | robustness |
| Severity | medium |
| Applies to | legacy, modern servers, http, stdio |
| Runs | while connected |
| Spec | server/tools#error-handling; server/tools#security-considerations |

## Why it matters

For every tool the tool policy allows (safe mode: tools marked ``readOnlyHint``, plus
``--allow-tool``; sandbox mode: all), mcp-touchstone sends a fixed catalogue of inputs built
from the tool's ``inputSchema``: missing required fields, ``null``, wrong types, out-of-range
integers, a 100,000-character string, odd Unicode, a list instead of an object. A crash or a
hang is high. A stack trace in the answer is medium. Accepting input the schema forbids, with
no protocol error and no ``isError: true``, is medium: servers MUST validate tool inputs. Only
inputs no coercion could rescue are judged that way.
