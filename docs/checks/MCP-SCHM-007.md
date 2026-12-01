# MCP-SCHM-007: no type constraints inside oneOf/anyOf branches

> Type constraints sit at the schema root, not inside ``oneOf`` / ``anyOf`` branches.

| | |
|---|---|
| Suite | schema |
| Severity | low |
| Applies to | legacy, modern servers, http, stdio |
| Runs | while connected |
| Spec | schema Tool.inputSchema (composition guidance) |

## Why it matters

The 2026-07-28 schema guidance: declare ``properties`` at the root and keep composition
branches to presence assertions such as ``required``. A branch that fails because of a type
error looks the same as a branch that does not apply, so type constraints inside branches are
not enforced for the branch that does not match, and the model gets no clear signal.
