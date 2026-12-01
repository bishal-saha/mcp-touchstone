# MCP-CONF-010: tool and prompt names are unique

> Tool and prompt names are unique.

| | |
|---|---|
| Suite | conformance |
| Severity | medium |
| Applies to | legacy, modern servers, http, stdio |
| Runs | while connected |
| Spec | server/tools#tool-names |

## Why it matters

Clients call tools and prompts by name. With two tools of the same name the client cannot know
which one runs; most keep the first or the last and hide the other. Tool names SHOULD be unique
within a server.
