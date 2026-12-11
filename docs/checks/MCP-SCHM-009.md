# MCP-SCHM-009: tool definitions are a reasonable size

> All tool definitions together stay a reasonable size.

| | |
|---|---|
| Suite | schema |
| Severity | low |
| Applies to | legacy, modern servers, http, stdio |
| Runs | while connected |
| Spec | benchmark: mcp-tool-shape (tokens per turn); heuristic thresholds |

## Why it matters

Clients send every tool definition to the model on every turn. In the author's tool-shape
benchmark, re-sending definitions on each turn was one of the two main sources of input
tokens. Estimated with four characters per token (a model's tokenizer will differ):
above 8,000 tokens is low, above 20,000 medium. The thresholds are a heuristic.
