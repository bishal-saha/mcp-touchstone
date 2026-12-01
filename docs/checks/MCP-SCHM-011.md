# MCP-SCHM-011: no near-duplicate tool names

> No two tools differ only in case or separators (``get_user`` and ``getUser``).

| | |
|---|---|
| Suite | schema |
| Severity | low |
| Applies to | legacy, modern servers, http, stdio |
| Runs | while connected |
| Spec | heuristic |

## Why it matters

Such pairs are usually one tool added twice under two naming styles, or two versions of one
tool. The model cannot tell them apart and picks one at random. (Exact duplicates are
MCP-CONF-010.) Heuristic.
