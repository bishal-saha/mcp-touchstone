# MCP-SCHM-002: tool schemas are valid JSON Schema

> Tool input and output schemas are valid JSON Schema.

| | |
|---|---|
| Suite | schema |
| Severity | high |
| Applies to | legacy, modern servers, http, stdio |
| Runs | while connected |
| Spec | basic/index#json-schema-usage |

## Why it matters

Schemas default to JSON Schema 2020-12 unless ``$schema`` names another dialect, and clients
MUST validate them in that dialect. An invalid schema is rejected or, worse, half-applied, so
the model is told one thing and calls are checked against another. A ``$schema`` that names an
unknown dialect is reported as info: clients that cannot read it must refuse it.
