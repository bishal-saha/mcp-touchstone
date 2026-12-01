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

mcp-touchstone is safe by default: in phase 1 it only sends `server/discover`, `initialize` and
the `*/list` calls, and never calls a tool. Every run prints the exact calls it made. Text that a
server sends (tool names, descriptions, errors) is printed with control characters removed, so a
malicious server cannot inject terminal escape codes into the report.

## Supported versions

Only the latest release receives fixes.

## Supply-chain measures

- GitHub Actions pinned to full commit SHAs; workflows default to `permissions: contents: read`.
- Dependencies locked in `uv.lock` with hashes; CI installs with `--frozen`.
- `pip-audit` checks the locked runtime dependencies for known vulnerabilities on every push.
- A CycloneDX SBOM is generated on every push (CI artifact `sbom`).
- `gitleaks` scans the full git history for committed secrets.
- Dependabot proposes weekly updates for Python packages and Actions.
