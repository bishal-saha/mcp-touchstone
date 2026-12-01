# Security policy

## Reporting a vulnerability in mcp-touchstone

Please **do not open a public issue** for security problems. Use GitHub's
[private vulnerability reporting](https://github.com/bishal-saha/mcp-touchstone/security/advisories/new)
for this repository. You will get an acknowledgement within 5 working days.

## Findings about other people's MCP servers

mcp-touchstone finds problems in MCP servers. If you find a security problem in someone else's
server with it, report it to that server's maintainers privately first. The project's own ecosystem
scan follows the same rule: maintainers are told privately and get 90 days before any specific
mention.

## Safety model

mcp-touchstone is safe by default. In `safe` mode it calls only tools that the server marks
`readOnlyHint: true` (plus any named with `--allow-tool`), and sends them the fuzz catalogue (a minimal valid input, invalid inputs, a very long string, unusual characters). `readOnlyHint` is the server's own claim and the spec says to treat it as untrusted, so for
servers you do not trust use `--mode sandbox`: the stdio server then runs in Docker with no
network, a read-only root, no Linux capabilities, an unprivileged user and memory, CPU and process
limits, and the container is always removed afterwards. HTTP servers get tool calls beyond safe
mode only with `--i-own-this-server`. Every run prints the exact calls it made and each tool it
called with how many inputs. Text that a
server sends (tool names, descriptions, errors) is printed with control characters removed, so a
malicious server cannot inject terminal escape codes into the report.

The security suite's attack payloads (path traversal, shell injection, server-side request
forgery: `MCP-SEC-004`) are sent **only** to a stdio server running in the sandbox, and everything
they touch (a canary file, marker files, a listener on the container's loopback) is inside the
container. Over HTTP, the security probes are ordinary read-only requests with one header changed,
plus a GET of the server's own OAuth metadata; credentials given with `--header` are never sent to
a metadata URL. Secrets found in error messages are never printed: only their kind, first four
characters and length.

`--judge claude` sends the text of borderline tool descriptions to the Claude API (Anthropic). It
is off by default, the report says how many characters were sent, and a hard US dollar cap per run
is checked before every call. The server's text is treated as hostile: it is escaped inside a
delimiter, the answer has a fixed shape, and the judge can only decide weak signals, never clear a
strong one.

## Supported versions

Only the latest release receives fixes.

## Supply-chain measures

- GitHub Actions pinned to full commit SHAs; workflows default to `permissions: contents: read`.
- Dependencies locked in `uv.lock` with hashes; CI installs with `--frozen`.
- `pip-audit` checks the locked runtime dependencies for known vulnerabilities on every push.
- A CycloneDX SBOM is generated on every push (CI artifact `sbom`).
- `gitleaks` scans the full git history for committed secrets.
- Dependabot proposes weekly updates for Python packages and Actions.
