# MCP-SCHM-010: a manageable number of tools

> The server does not offer more tools than a model can choose between well.

| | |
|---|---|
| Suite | schema |
| Severity | low |
| Applies to | legacy, modern servers, http, stdio |
| Runs | while connected |
| Spec | benchmark: mcp-tool-shape (exploratory calls); heuristic thresholds |

## Why it matters

In the author's tool-shape benchmark, the server with more, narrower tools drew more exploratory
calls (4.5 against 1.1 per ticket-triage task for one model). Many clients also cap how many
tools they pass to a model. Above 40 tools is low, above 100 medium; the thresholds are a
heuristic.
