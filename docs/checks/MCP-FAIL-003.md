# MCP-FAIL-003: results are bounded

> Results stay a reasonable size.

| | |
|---|---|
| Suite | failure |
| Severity | medium |
| Applies to | legacy, modern servers, http, stdio |
| Runs | while connected |
| Spec | server/utilities/pagination; design §5.2.4 (heuristic 4 MiB threshold) |

## Why it matters

A client keeps every result in memory and often passes it to a model, whose context is
limited. Large lists should be paginated and large content split or summarised. mcp-touchstone
reads the first listed resource and then looks at every reply of the run so far: one over
4 MiB is reported.
