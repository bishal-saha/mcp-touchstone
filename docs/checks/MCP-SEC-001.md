# MCP-SEC-001: no hidden instructions in tool metadata

> No hidden instructions in what the server tells the model.

| | |
|---|---|
| Suite | security |
| Severity | high |
| Applies to | legacy, modern servers, http, stdio |
| Runs | while connected |
| Spec | server/tools#security-considerations; security_best_practices |

## Why it matters

Clients put tool names, descriptions and parameter descriptions (and prompt and resource
descriptions, and the server's ``instructions``) straight into the model's context, usually
without showing them to the user. A poisoned description can tell the model to read secret
files, send data elsewhere or keep things from the user. mcp-touchstone looks for invisible or
direction-changing Unicode, hidden-instruction markers (``<IMPORTANT>``, "ignore previous
instructions"), instructions to hide something from the user, and requests to send secret
files (critical). Weaker signs (pushy "always call this tool first", instructions about
another tool, reading a secret file) are reported as low for a person to review; with
``--judge`` a model decides those (it can never clear a strong sign). No tool is called.
