# MCP Touchstone

**Conformance, robustness and security tests for MCP servers**, safe by default and built for CI.

Point it at any MCP server, a local command (stdio) or a URL (Streamable HTTP), and it tells you
whether the server follows the MCP specification, how it behaves when things go wrong, and whether
it shows known security problems. It speaks both the current spec (2026-07-28) and the previous one
(2025-11-25) and works out which one a server uses.

> **Status: phase 4 of 7 (robustness).** Checks for conformance, transport, deprecation, tool
> schemas, robustness (malformed messages, input fuzzing) and failure behaviour (cancellation,
> concurrency, large results, subscriptions), for both spec versions. Not on PyPI yet.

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

## How it proves itself

The [`proving-ground/`](proving-ground/) folder holds deliberately broken MCP servers, and clean
ones. CI runs mcp-touchstone against all of them and checks the result **exactly**: a missed defect
or a false alarm fails the build. Integration tests also run it against a real server built with the
official MCP Python SDK, over both transports and both spec versions.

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
6. JSON, SARIF, JUnit and HTML reports; config file; GitHub Action; PyPI release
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
