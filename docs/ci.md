# Continuous integration

## GitHub Actions

```yaml
jobs:
  mcp:
    runs-on: ubuntu-latest
    permissions:
      contents: read
      security-events: write
    steps:
      - uses: actions/checkout@v7
      - uses: bishal-saha/mcp-touchstone/action@v0.1.0
        with:
          command: uv run python server.py
          args: --suite conformance --suite schema --suite security
          fail-on: medium
```

| Input | Meaning |
|---|---|
| `command` / `url` | The server (or set it in `mcp-touchstone.toml`). |
| `args` | Extra arguments for `mcp-touchstone run`. |
| `fail-on` | Severity that fails the job (default: config, else `high`). |
| `version` | mcp-touchstone version from PyPI (default: latest). |
| `sarif`, `upload-sarif`, `category` | Where the SARIF goes, whether it is uploaded, and the code-scanning category (one per server when a repository tests several). |

The job's steps: run (always writes the SARIF), upload to code scanning, then fail with the run's
exit code (`1` findings, `2` the server could not be tested). Pin the action to a release tag or
a commit SHA.

## Other CI systems

```bash
uvx mcp-touchstone run --report junit=junit.xml --report sarif=results.sarif -- python server.py
```

JUnit XML is understood by GitLab, Jenkins, Azure DevOps and CircleCI; SARIF by most security
dashboards. Exit codes: `0` clean, `1` findings at or above `--fail-on` (or a stale baseline
entry, or a crashed check), `2` the server could not be tested.

## Adopting on an existing server

Write a baseline once, commit it, and run with it in CI: known findings pass, new ones fail, and
fixed ones must be removed from the file (a stale entry fails the run).

```bash
mcp-touchstone run --write-baseline mcp-touchstone-baseline.json
mcp-touchstone run --baseline mcp-touchstone-baseline.json
```

## pre-commit

```yaml
- repo: https://github.com/bishal-saha/mcp-touchstone
  rev: v0.1.0
  hooks:
    - id: mcp-touchstone-schema
      args: ["--", "uv", "run", "python", "server.py"]
```

Only the tool-schema checks: they are fast and need no tool calls.
