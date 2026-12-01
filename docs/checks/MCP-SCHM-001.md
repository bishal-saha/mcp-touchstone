# MCP-SCHM-001: inputSchema root is type "object"

> Every tool's ``inputSchema`` has ``"type": "object"`` at its root.

| | |
|---|---|
| Suite | schema |
| Severity | high |
| Applies to | legacy, modern servers, http, stdio |
| Runs | while connected |
| Spec | schema Tool.inputSchema; server/tools#tool |

## Why it matters

Tool arguments are always a JSON object, and the 2026-07-28 schema makes ``type: "object"``
required at the root of ``inputSchema``. Clients and SDKs that build argument forms or
validate calls from the schema break, or drop the tool, without it.
