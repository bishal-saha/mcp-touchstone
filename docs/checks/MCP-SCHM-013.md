# MCP-SCHM-013: required parameters are declared consistently

> ``required`` names only declared parameters, and required parameters are marked so.

| | |
|---|---|
| Suite | schema |
| Severity | medium |
| Applies to | legacy, modern servers, http, stdio |
| Runs | while connected |
| Spec | JSON Schema 2020-12 required; heuristic on descriptions |

## Why it matters

A name in ``required`` that is not in ``properties`` is a typo or a renamed parameter: with
``additionalProperties: false`` no call can ever be valid (medium), otherwise it is low. Schemas
with ``patternProperties`` or an ``additionalProperties`` schema are not judged. A parameter
whose own
description says it is required (without "not", "only", "if", "optional", ...), but which is
missing from ``required``, lets the model leave it out (low, heuristic: it reads the
description).
