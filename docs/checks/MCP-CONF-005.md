# MCP-CONF-005: initialize result is complete

> The ``initialize`` result names the version, the capabilities and the server.

| | |
|---|---|
| Suite | conformance |
| Severity | high |
| Applies to | legacy servers, http, stdio |
| Runs | while connected |
| Spec | 2025-11-25 basic/lifecycle#initialization; schema InitializeResult |

## Why it matters

For 2025-11-25 and earlier, ``initialize`` opens the session. Its result MUST carry the
``protocolVersion`` the server chose, its ``capabilities`` and ``serverInfo`` with a ``name``
and a ``version``. Clients decide what to call, and show users what they connected to, from
this result.
