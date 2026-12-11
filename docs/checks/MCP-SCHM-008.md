# MCP-SCHM-008: tools and required parameters are described

> Tools and their required parameters have descriptions a model can act on.

| | |
|---|---|
| Suite | schema |
| Severity | medium |
| Applies to | legacy, modern servers, http, stdio |
| Runs | while connected |
| Spec | benchmark: mcp-tool-shape (descriptions); schema Tool.description |

## Why it matters

The description is how a model decides which tool to call and what to pass. In the author's
tool-shape benchmark the endpoint-wrapper server, whose descriptions were "accurate and well
written", reached 100% task success on both models. A tool without a description is medium;
a very short one (under 12 characters, or just the name again) and required parameters
without a description are low.
