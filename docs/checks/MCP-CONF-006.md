# MCP-CONF-006: ping is answered with an empty result

> ``ping`` is answered with an empty result.

| | |
|---|---|
| Suite | conformance |
| Severity | high |
| Applies to | legacy servers, http, stdio |
| Runs | while connected |
| Spec | 2025-11-25 basic/utilities/ping |

## Why it matters

In 2025-11-25 and earlier, either side may send ``ping`` to check the other is alive, and the
receiver MUST answer promptly with an empty result. Clients and gateways use it as a health
check; a server that errors on ping looks dead. (2026-07-28 removed ``ping``.)
