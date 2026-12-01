# MCP-FAIL-001: cancelled requests are not answered

> A cancelled request is not answered.

| | |
|---|---|
| Suite | failure |
| Severity | medium |
| Applies to | legacy, modern servers, stdio |
| Runs | while connected |
| Spec | basic/patterns/cancellation |

## Why it matters

On stdio a client cancels a request with ``notifications/cancelled``; the server SHOULD stop
the work and MUST NOT send a response for it. A server that ignores cancellations keeps
running work nobody wants (and may be billed for), and its late answer can confuse the client.
mcp-touchstone starts one allowed tool call, cancels it at once and waits 3 seconds: no answer
passes; an answer more than a second after the cancel is a finding; a tool that answers faster
than that cannot be judged and the check is skipped.
