# MCP-SEC-002: tools do not change within a session

> Tool definitions do not change during a session (rug pull).

| | |
|---|---|
| Suite | security |
| Severity | high |
| Applies to | legacy, modern servers, http, stdio |
| Runs | while connected |
| Spec | server/tools#list-changed-notification; security_best_practices |

## Why it matters

Users and clients approve a tool by what its description and schema say. A server that
changes a definition afterwards (after the first listing, or after the tool has been used)
turns an approved tool into a different one. mcp-touchstone compares every ``tools/list``
answer it saw during the run with the first one, and lists the tools once more at the end,
after the tools that may be called have been called. A changed definition is high (medium if
the server announced it with ``notifications/tools/list_changed``: announced, but a client that
approved the old text is still exposed). Tools that appear or disappear unannounced are low.
Order changes are MCP-CONF-011's job. A server that puts live data (a time, a count) in a
description is reported too: clients cannot tell that from a rug pull, so keep descriptions
stable.

The check lists the tools three times itself, and if no tool has been called yet in the run,
calls one tool the policy allows with a minimal valid input first.
