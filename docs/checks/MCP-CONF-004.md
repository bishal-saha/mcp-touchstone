# MCP-CONF-004: cacheable results carry valid cache hints

> List and resource-read results carry valid cache hints.

| | |
|---|---|
| Suite | conformance |
| Severity | high |
| Applies to | modern servers, http, stdio |
| Runs | after the connection is closed |
| Spec | server/utilities/caching#cacheable-results |

## Why it matters

``tools/list``, ``prompts/list``, ``resources/list``, ``resources/templates/list`` and
``resources/read`` results MUST carry ``ttlMs`` (an integer of 0 or more) and ``cacheScope``
(``"public"`` or ``"private"``), and every page of one list MUST use the same
``cacheScope``. ``cacheScope`` decides whether a shared cache (a gateway, a proxy) may hand
one user's result to another, so a wrong value can leak data. (``server/discover`` is covered
by MCP-CONF-001.)
