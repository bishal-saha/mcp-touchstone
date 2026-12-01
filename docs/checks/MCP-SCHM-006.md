# MCP-SCHM-006: tool annotations are present and coherent

> Tools say whether they change data, and their hints agree with each other.

| | |
|---|---|
| Suite | schema |
| Severity | medium |
| Applies to | legacy, modern servers, http, stdio |
| Runs | while connected |
| Spec | schema ToolAnnotations; server/tools#tool |

## Why it matters

``readOnlyHint`` tells a client that a tool does not modify its environment, so it can run
without asking the user; without it a careful client must assume the worst. mcp-touchstone's
own safe mode only ever calls tools marked read-only. Missing ``readOnlyHint`` is low. Hints
that are not booleans, or a tool that is both read-only and destructive (``destructiveHint`` is
meaningful only when ``readOnlyHint`` is false), are medium: clients will misread them.
Annotations are untrusted hints; this checks that they are coherent, not that they are true.
