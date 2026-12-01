# MCP-CONF-011: tools/list order is deterministic

> ``tools/list`` returns tools in the same order every time.

| | |
|---|---|
| Suite | conformance |
| Severity | medium |
| Applies to | modern servers, http, stdio |
| Runs | while connected |
| Spec | server/tools#listing-tools |

## Why it matters

Clients cache the tool list and put it in the model's prompt; a different order on every call
defeats both caching and LLM prompt-cache hits. The spec says servers SHOULD keep the order
stable while the set of tools is unchanged. The check lists the tools twice and compares.
