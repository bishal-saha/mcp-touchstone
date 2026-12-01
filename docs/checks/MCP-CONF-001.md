# MCP-CONF-001: server/discover result is complete

> ``server/discover`` returns a complete result.

| | |
|---|---|
| Suite | conformance |
| Severity | high |
| Applies to | modern servers, http, stdio |
| Runs | while connected |
| Spec | server/discover; schema DiscoverResult, CacheableResult, Result |

## Why it matters

Modern servers MUST implement ``server/discover``. Its result lists the protocol versions the
server supports and its capabilities, and like every 2026-07-28 result it carries
``resultType``; because it can be cached it also carries ``ttlMs`` and ``cacheScope``.
Clients rely on all of these to pick a version and to cache safely.
