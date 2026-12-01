# MCP-SCHM-005: no sensitive parameters in x-mcp-header

> Sensitive parameters are not mirrored into HTTP headers.

| | |
|---|---|
| Suite | schema |
| Severity | medium |
| Applies to | modern servers, http, stdio |
| Runs | while connected |
| Spec | server/tools#x-mcp-header (warning on sensitive parameters) |

## Why it matters

``x-mcp-header`` copies an argument into a header that every proxy, load balancer and log
along the way can see. The spec says servers SHOULD NOT mark passwords, API keys, tokens or
personal data this way. Heuristic on the words of the parameter and header names
(``api_key``, ``authToken``, ``Session-Id``; not ``max_tokens`` or ``author``).
