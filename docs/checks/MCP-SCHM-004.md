# MCP-SCHM-004: x-mcp-header annotations are valid

> ``x-mcp-header`` annotations follow the spec's rules.

| | |
|---|---|
| Suite | schema |
| Severity | high |
| Applies to | modern servers, http, stdio |
| Runs | while connected |
| Spec | server/tools#x-mcp-header; basic/transports/streamable-http#custom-headers |

## Why it matters

``x-mcp-header`` mirrors a tool argument into an ``Mcp-Param-*`` HTTP header so gateways can
route on it. Its value MUST be a non-empty HTTP token, unique (ignoring case) within the
schema, on an integer, string or boolean parameter (never ``number``) that is reachable from
the root through ``properties`` only. Clients on Streamable HTTP MUST drop a tool whose
annotation breaks any rule, so the tool silently disappears for them.
