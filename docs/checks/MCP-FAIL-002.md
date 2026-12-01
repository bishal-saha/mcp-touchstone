# MCP-FAIL-002: concurrent requests are all answered

> Requests sent at the same time are all answered, and answered the same.

| | |
|---|---|
| Suite | failure |
| Severity | medium |
| Applies to | legacy, modern servers, http, stdio |
| Runs | while connected |
| Spec | basic/index#requests (servers SHOULD handle concurrent requests) |

## Why it matters

Clients pipeline requests: an agent may list tools while another call is running. A server
SHOULD handle concurrent requests; one that drops, mixes up or serialises them into timeouts
breaks clients in ways that are hard to reproduce. mcp-touchstone sends 8 identical list
requests at once and expects 8 identical answers.
