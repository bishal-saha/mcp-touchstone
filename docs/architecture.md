# Architecture

mcp-touchstone is a black-box tester: it talks to a running MCP server exactly as a client would,
and sometimes exactly as a broken or hostile client would. Nothing in it needs the server's code.

```
 mcp-touchstone run ──► config (mcp-touchstone.toml) + command line ──► resolve()
        │
        ▼
 run_target(target, policy, sandbox, judge, pins)
        │
        ├─ connect ─── StdioConnection │ SandboxedStdioConnection (Docker) │ HttpConnection
        │                  └─ raw JSON-RPC: sends anything, records everything (jsonrpc.py)
        ├─ negotiate ── server/discover (2026-07-28) or initialize (2025-11-25), with evidence
        ├─ inventory ── tools, resources, templates, prompts (paginated, bounded)
        ├─ ToolPolicy ─ which tools may be called (safe │ sandbox │ owner)
        │
        ├─ checks ───── conformance · transport · deprecation · schema · security (static, HTTP)
        ├─ late checks ─ failure · robustness · security (rug pull, canaries, leaks): call tools
        ├─ close
        └─ after-close checks (shutdown behaviour, reconnect, every reply seen)
        │
        ▼
 Report ──► accepted findings ([[ignore]], baseline) ──► terminal │ json │ sarif │ junit │ html
```

## The pieces

| Module | Job |
|---|---|
| `jsonrpc.py` | Build requests, classify incoming lines (response, error, notification, request, invalid) without validating them. |
| `transport/` | stdio (one process, line framing, stderr tail, stray-message recording) and Streamable HTTP (JSON and SSE answers, session ids for legacy servers, raw probes). |
| `sandbox.py` | Run a stdio server in Docker: no network, read-only root, no capabilities, unprivileged user, limits; containers always removed. |
| `session.py` | The agreed era, the headers and `_meta` each era needs, the tool policy (`UnsafeCallError`), the history of every exchange. |
| `inventory.py` | List what the server offers, following cursors with a hard page limit. |
| `checks/` | One class per check: id, suite, severity, spec reference, eras, transports, `late`/`after_close`, OWASP tags, and a docstring that becomes its documentation page. |
| `fuzz.py`, `poisoning.py`, `rugpull.py`, `canaries.py`, `leaks.py` | The logic behind the robustness and security checks, unit-tested on their own. |
| `judge.py` | Optional decision on weak poisoning signals (mock, or Claude with a hard dollar cap). |
| `config.py` | `mcp-touchstone.toml`: strict keys, environment-only header values, accepted findings. |
| `report/` | The `Report` model, fingerprints, baseline, and one writer per format. |
| `accuracy.py` | The proving-ground scorecard behind `tools/accuracy`. |

## Rules the code keeps

1. **Every check is a black-box observation with a spec reference.** A check that did not test
   anything says *skipped* with the reason; it never reports *passed* for nothing.
2. **Only `Session` sends tool calls**, and only for tools the policy allows. A bug in a check can
   at worst send a refused request.
3. **Server text is untrusted everywhere**: terminal (control and bidi characters removed), HTML
   (escaped + CSP), XML, JSON, the judge's prompt (escaped inside a delimiter).
4. **One defect, one place to look**: a finding belongs to the check whose rule it breaks; other
   checks skip what is not theirs (stack traces in errors are robustness, not a leak).
5. **Checks gather their own evidence** and do not depend on which other suites ran.

See the ADRs in [`adr/`](adr/) for the decisions behind these.
