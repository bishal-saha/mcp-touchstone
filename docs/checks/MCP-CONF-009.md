# MCP-CONF-009: listed items have the required fields

> Listed tools, resources and prompts have the fields clients rely on.

| | |
|---|---|
| Suite | conformance |
| Severity | high |
| Applies to | legacy, modern servers, http, stdio |
| Runs | while connected |
| Spec | server/tools#tool; server/resources; server/prompts; schema Tool, Resource, Prompt |

## Why it matters

Every tool needs a string ``name`` and an ``inputSchema`` that is a JSON Schema object (never
``null``); every prompt a ``name``; every resource a ``uri`` and a ``name``; every resource
template a ``uriTemplate`` and a ``name``. A client that cannot read one entry often drops the
whole list.
