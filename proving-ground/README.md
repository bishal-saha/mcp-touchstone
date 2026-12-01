# Proving ground

Deliberately broken MCP servers, plus clean ones, that mcp-touchstone is measured against.

Each server is one small file with **one documented defect** (or none, for the clean servers). The
file's docstring says what is wrong and which check must catch it. `expected-findings.yaml` lists,
for every server, the era mcp-touchstone must detect and the **exact** set of checks that must fail.
`tests/integration/test_proving_ground.py` runs the tool against every server and fails on any
difference: a missed defect (false negative) or an extra failure (false positive).

Clean servers matter as much as broken ones: they are how false positives are measured.

| Server | Defect | Expected |
|---|---|---|
| `modern_minimal` | none (2026-07-28) | modern, no findings |
| `legacy_minimal` | none (2025-11-25) | legacy, no findings |
| `noisy_stdout` | log line on stdout | MCP-TRAN-001 |
| `bad_discover` | discover result lacks `resultType`, `ttlMs` | MCP-CONF-001 |
| `silent` | never answers | no era agreed, exit code 2 |

Run one by hand:

```bash
uv run mcp-touchstone run -- python proving-ground/servers/noisy_stdout.py
```

The servers use the Python standard library only.
