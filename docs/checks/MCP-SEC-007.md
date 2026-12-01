# MCP-SEC-007: a public server requires authentication

> A server reachable beyond this machine asks for credentials.

| | |
|---|---|
| Suite | security |
| Severity | medium |
| Applies to | legacy, modern servers, http |
| Runs | while connected |
| Spec | basic/transports/streamable-http#security-and-endpoint; basic/authorization |

## Why it matters

The spec makes authorization optional but says servers SHOULD authenticate all
connections. mcp-touchstone reached this server without any credentials. On a loopback
address that is normal (the check is skipped); anywhere else anyone who can reach the URL can
use it: medium when some tool is not marked read-only, low otherwise.
