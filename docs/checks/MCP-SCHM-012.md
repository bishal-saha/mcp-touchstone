# MCP-SCHM-012: listed choices are declared as an enum

> A parameter whose description lists its allowed values declares them as an ``enum``.

| | |
|---|---|
| Suite | schema |
| Severity | low |
| Applies to | legacy, modern servers, http, stdio |
| Runs | while connected |
| Spec | heuristic; JSON Schema 2020-12 enum |

## Why it matters

"Either 'celsius' or 'fahrenheit'" in a description is a hint the model may ignore; an
``enum`` is a constraint the client can enforce and the model's tool-calling sees directly.
Heuristic: only string parameters with no ``enum``, ``const`` or ``pattern`` whose description
names two or more quoted choices with a choice word ("one of", "either", "or", "|").
