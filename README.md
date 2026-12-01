# MCP Touchstone

**Conformance, robustness and security tests for MCP servers**, safe by default and built for CI.

Point it at any MCP server, a local command (stdio) or a URL (Streamable HTTP), and it tells you
whether the server follows the MCP specification, how it behaves when things go wrong, and whether
it shows known security problems. It speaks both the current spec (2026-07-28) and the previous one
(2025-11-25) and works out which one a server uses.

> **Status: phase 6 of 7 (reports and CI).** 53 checks in seven suites (conformance, transport,
> deprecation, tool schemas, robustness, failure behaviour, security) for both spec versions;
> JSON, SARIF, JUnit and HTML reports; a config file, baselines and a GitHub Action. Not on PyPI
> yet.

## Quick start

```bash
uv sync
uv run mcp-touchstone run -- python proving-ground/servers/noisy_stdout.py
uv run mcp-touchstone run --url http://127.0.0.1:8000/mcp
uv run mcp-touchstone checks
# also run the official MCP conformance suite (HTTP only; it calls tools, so only on your server):
uv run mcp-touchstone run --url http://127.0.0.1:8000/mcp --with-official --i-own-this-server
```

Official-suite failures are reported as `medium` at most (`info` for scenarios the official suite
does not score), because some of its scenarios expect the SDKs' test fixture rather than a real
server. Use `--fail-on medium` to make them fail a build.

Every check is documented, with the spec rule it enforces and why it matters, in
[`docs/checks/`](docs/checks/README.md).

Exit codes: `0` no finding at or above `--fail-on` (default `high`), `1` at least one, `2` the
server could not be tested.

## Safe by default

| Mode | Tools it may call | How |
|---|---|---|
| `safe` (default) | tools the server marks `readOnlyHint: true`, plus `--allow-tool NAME` | stdio or HTTP |
| `--mode sandbox` | every tool | stdio only: the server runs in Docker with no network, a read-only root, no capabilities, an unprivileged user and resource limits |
| `--i-own-this-server` | every tool | HTTP servers you own (also needed for `--with-official`) |

`readOnlyHint` is the server's own claim. Safe mode sends read-only tools only invalid or minimal
inputs, but a server that lies about a destructive tool can still be harmed by it: test servers you
do not trust with `--mode sandbox`. With no network inside the sandbox, `npx -y`/`uvx` cannot
download; the server must run offline from the mounted folder (`--sandbox-mount`, default the
current folder, read-only) or from `--sandbox-image`.

Every report lists the exact calls it made and **each tool it called, with how many inputs**.

## Security checks

| Check | What it looks for | Needs |
|---|---|---|
| `MCP-SEC-001` | hidden instructions in tool, parameter, prompt and resource text, and server `instructions` (invisible Unicode, `<IMPORTANT>`-style markers, hiding things from the user, sending secret files) | nothing: static |
| `MCP-SEC-002` | tool definitions that change during a session, including after a tool was used | nothing |
| `MCP-SEC-003` | tool definitions that differ after a reconnect, or from the pins of an earlier run | `--pins FILE` for the pins |
| `MCP-SEC-004` | string arguments that reach any file, a shell or the network (canary file, marker files, a loopback listener, all inside the container) | `--mode sandbox` |
| `MCP-SEC-005` | secrets, environment dumps and internal paths in error messages | nothing |
| `MCP-SEC-006…009` | HTTP: foreign `Origin` refused with 403, a public server asks for credentials, missing and made-up tokens refused with 401, OAuth protected-resource metadata present and coherent | HTTP; `--header "Authorization: ..."` for 008 |

These are **known-pattern checks**: passing means none of these patterns was found, not that the
server is safe. Not testable from outside: whether a server validates the *audience* of real tokens
or passes tokens through to other services.

Weak poisoning signs ("always call this tool first", instructions about another tool) are low
findings for a person to review. `--judge claude` lets Claude decide them instead
(`pip install 'mcp-touchstone[judge]'`, `ANTHROPIC_API_KEY` in the environment or a gitignored
`.env`). It sends that server text to Anthropic, never decides a strong sign, and stops at a hard
cap (`--judge-budget-usd`, default 0.25, checked before every call). `--judge mock` is an offline
stand-in for tests and demos.

## In CI

### GitHub Action

```yaml
permissions:
  contents: read
  security-events: write   # to show findings in code scanning

steps:
  - uses: actions/checkout@v7
  - uses: bishal-saha/mcp-touchstone/action@v0.1.0
    with:
      command: python server.py          # or: url: http://127.0.0.1:8000/mcp
      args: --suite conformance --suite security
      fail-on: medium
```

The Action runs the tool, writes SARIF and uploads it to code scanning, then fails the job if an
open finding is at or above `fail-on`. Findings point at the server's entry file
(`--sarif-location` to change it) and carry OWASP MCP Top 10 tags (2025 edition, beta).

### Reports

`--report FORMAT=PATH` (repeatable) writes `json` (the full, versioned record), `sarif` (code
scanning), `junit` (any CI test view) or `html` (one self-contained page, no scripts).
`--format json` prints JSON instead of the terminal report.

### `mcp-touchstone.toml`

```toml
[run]
command = ["python", "server.py"]
fail_on = "medium"
suites = ["conformance", "schema", "security"]
headers = { Authorization = "Bearer ${MCP_TOKEN}" }   # values come from the environment only
reports = { sarif = "mcp-touchstone.sarif" }

[[ignore]]
check = "MCP-SEC-004"
match = "tool 'read_file'"
reason = "read_file exists to read any file the user names"
```

With the file in place, `mcp-touchstone run` needs no arguments. Files it names (`pins`,
`baseline`, `reports`) are relative to the config file; `sarif_location` is relative to the
repository root. The command line wins over the
file. Accepted findings stay in every report, marked with their reason (dismissed in code
scanning), and never fail the run; an `[[ignore]]` that matches nothing is pointed out.

### Adopting on an existing server: the baseline

```bash
mcp-touchstone run --write-baseline mcp-touchstone-baseline.json -- python server.py   # once
mcp-touchstone run --baseline mcp-touchstone-baseline.json -- python server.py         # in CI
```

Known findings pass, new ones fail, and an entry whose problem is fixed is *stale* and fails the run
until it is removed, so the baseline only shrinks.

### pre-commit (tool-schema checks only)

```yaml
- repo: https://github.com/bishal-saha/mcp-touchstone
  rev: v0.1.0
  hooks:
    - id: mcp-touchstone-schema
      args: ["--", "uv", "run", "python", "server.py"]   # your project's environment, not the hook's
```

### Docker

`docker build -t mcp-touchstone .`, then for an HTTP server on the same machine:
`docker run --rm --network host mcp-touchstone run --url http://127.0.0.1:8000/mcp` (Docker Engine
on Linux). With Docker Desktop, `--network host` does not reach the host's `127.0.0.1`: let the
server listen on all interfaces and use `--url http://host.docker.internal:8000/mcp`. To test a
stdio server, build an image `FROM` this one with the server added. `--mode sandbox` is meant for
running on the host, where Docker is.

## How it proves itself

The [`proving-ground/`](proving-ground/) folder holds deliberately broken MCP servers, and clean
ones. CI runs mcp-touchstone against all of them and checks the result **exactly**: a missed defect
or a false alarm fails the build. Integration tests also run it against a real server built with the
official MCP Python SDK, over both transports and both spec versions.

<!-- accuracy:start -->
*Run `tools/accuracy --write` from the repository root to fill in this table.*
<!-- accuracy:end -->

## Development

```bash
uv sync
make check              # ruff, format, mypy (strict), unit tests
make test-integration   # proving ground + official SDK reference
```

## Roadmap

1. Skeleton: transports, spec-version detection, inventory, check registry, terminal report
2. Conformance suite (both spec versions; wraps the official conformance suite where it fits)
3. Tool-schema quality
4. Sandbox, robustness fuzzing, failure behaviour (cancellation, concurrency, timeouts)
5. Security: tool poisoning, description changes, leaky errors, injection canaries, HTTP auth
6. JSON, SARIF, JUnit and HTML reports; config file; baseline; GitHub Action; release-ready package
7. Proving-ground results, docs, ecosystem scan

## Related tools

- [MCP conformance suite](https://github.com/modelcontextprotocol/conformance) (official): protocol
  conformance for SDK authors. mcp-touchstone tests deployed servers black-box, safely, and adds
  robustness, failure-behaviour and security checks; `--with-official` runs the official suite too
  and shows both in one report.
- [MCP Inspector](https://github.com/modelcontextprotocol/inspector) (official): an interactive
  debugger. mcp-touchstone is an automated test suite for CI.

## Licence

MIT. See [LICENSE](LICENSE).
