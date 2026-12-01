# MCP-DEPR-002: no deprecated logging capability

> The server declares the deprecated ``logging`` capability.

| | |
|---|---|
| Suite | deprecation |
| Severity | info |
| Applies to | modern servers, http, stdio |
| Runs | while connected |
| Spec | deprecated (SEP-2577); server/utilities/logging |

## Why it matters

Logging over MCP (``notifications/message``) is deprecated as of 2026-07-28 and may be removed
from the first revision released on or after 2027-07-28. Log to stderr (stdio) or use
OpenTelemetry instead.
