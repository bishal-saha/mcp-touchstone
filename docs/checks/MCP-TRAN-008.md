# MCP-TRAN-008: notifications are answered with 202

> A notification POST is answered with 202 Accepted.

| | |
|---|---|
| Suite | transport |
| Severity | high |
| Applies to | legacy servers, http |
| Runs | while connected |
| Spec | 2025-11-25 basic/transports#sending-messages-to-the-server |

## Why it matters

In 2025-11-25 Streamable HTTP, a POST that carries a notification (such as
``notifications/initialized``) MUST get 202 Accepted with no body. Other answers make clients
think the session failed to start.
