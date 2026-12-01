"""One run against one server, and the plain-data report it produces.

``run_target`` does the whole job: connect, agree the era, list what the server offers, run every
applicable check, close. The ``Report`` is pure data, so the terminal renderer and later the JSON,
SARIF and JUnit writers all start from the same object.
"""

from __future__ import annotations

import shlex
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import dataclass, field, replace
from pathlib import Path

from mcp_touchstone import __version__
from mcp_touchstone.checks import (
    Context,
    Finding,
    Outcome,
    Severity,
    Status,
    run_checks,
    select_checks,
)
from mcp_touchstone.config import Ignore
from mcp_touchstone.inventory import Inventory, collect_inventory
from mcp_touchstone.judge import Judge
from mcp_touchstone.official import OFFICIAL_PACKAGE, OFFICIAL_TIMEOUT, run_official
from mcp_touchstone.protocol import LATEST_LEGACY, LATEST_MODERN, Era
from mcp_touchstone.sandbox import SandboxedStdioConnection, SandboxSpec
from mcp_touchstone.session import (
    Negotiation,
    NegotiationError,
    Profile,
    Session,
    ToolPolicy,
    negotiate,
)
from mcp_touchstone.transport import Connection, TransportError
from mcp_touchstone.transport.http import HttpConnection
from mcp_touchstone.transport.stdio import StdioConnection


@dataclass(frozen=True)
class Target:
    """A server to test: a command to start (stdio) or a URL (Streamable HTTP)."""

    command: list[str] | None = None
    url: str | None = None
    headers: dict[str, str] | None = None  # sent with every HTTP request (--header)

    def __post_init__(self) -> None:
        if (self.command is None) == (self.url is None):
            raise ValueError("give either a command or a URL")
        if self.headers and self.url is None:
            raise ValueError("headers apply to HTTP servers only")

    def describe(self) -> str:
        return self.url if self.url is not None else shlex.join(self.command or [])


@dataclass
class Report:
    tool_version: str
    target: str
    transport: str
    negotiation: Negotiation
    inventory: Inventory
    outcomes: list[Outcome]
    calls: dict[str, int]
    stderr_tail: str = ""
    official_ran: bool = False
    tool_calls: dict[str, int] = field(default_factory=dict)  # tool name -> inputs sent
    sandbox: str | None = None  # how the server was isolated, when it was
    # [[ignore]] entries that matched nothing, and baseline entries that are fixed now
    unused_ignores: list[str] = field(default_factory=list)
    stale: list[str] = field(default_factory=list)
    judge: str | None = None  # what the --judge did (calls, text sent, spend)
    source: str | None = None  # file SARIF results point at (--sarif-location)

    def findings(self) -> list[Finding]:
        return [finding for outcome in self.outcomes for finding in outcome.findings]

    def open_findings(self) -> list[Finding]:
        """The findings that count: not accepted in the config file or the baseline."""
        return [finding for finding in self.findings() if finding.accepted is None]

    def worst_severity(self) -> Severity | None:
        return max((finding.severity for finding in self.open_findings()), default=None)

    def exit_code(self, fail_on: Severity) -> int:
        """1 if any finding is at least ``fail_on``, or if a check crashed (never a silent pass)."""
        if any(outcome.status is Status.ERROR for outcome in self.outcomes) or self.stale:
            return 1
        worst = self.worst_severity()
        return 1 if worst is not None and worst >= fail_on else 0


def apply_ignores(report: Report, ignores: list[Ignore]) -> None:
    """Mark findings covered by an ``[[ignore]]`` as accepted, with its reason; note the entries
    that matched nothing (the problem may be fixed: the entry can go)."""
    used: set[int] = set()
    for outcome in report.outcomes:
        marked = []
        for finding in outcome.findings:
            for number, ignore in enumerate(ignores):
                if finding.accepted is None and ignore.covers(finding.check_id, finding.message):
                    finding = replace(finding, accepted=f"config: {ignore.reason}")
                    used.add(number)
            marked.append(finding)
        outcome.findings = marked
    report.unused_ignores = [
        f"{ignore.check}" + (f" ({ignore.match})" if ignore.match else "")
        for number, ignore in enumerate(ignores)
        if number not in used
    ]


@dataclass
class RunFailed(Exception):
    """The run could not get as far as the checks (exit code 2)."""

    message: str
    evidence: list[str] = field(default_factory=list)
    stderr_tail: str = ""

    def __str__(self) -> str:
        return self.message


@dataclass(frozen=True)
class OfficialOptions:
    package: str = OFFICIAL_PACKAGE
    timeout: float = OFFICIAL_TIMEOUT


async def run_target(
    target: Target,
    *,
    profile: Profile = "auto",
    timeout: float = 10.0,
    official: OfficialOptions | None = None,
    suites: list[str] | None = None,
    policy: ToolPolicy | None = None,
    sandbox: SandboxSpec | None = None,
    fuzz_budget: int = 200,
    judge: Judge | None = None,
    pins: Path | None = None,
) -> Report:
    selected = select_checks(suites)  # raises ValueError before anything starts
    policy = policy or ToolPolicy()
    sandboxed = policy.mode == "sandbox"
    if sandboxed and target.command is None:
        raise ValueError("--mode sandbox runs stdio servers only")
    sandbox = sandbox or SandboxSpec()
    conn = _connect(target, sandbox if sandboxed else None)

    @asynccontextmanager
    async def reconnect() -> AsyncIterator[Session]:
        """A fresh connection, opened exactly like the first one (same sandbox, same headers)."""
        again = _connect(target, sandbox if sandboxed else None)
        async with again:
            yield await negotiate(again, profile=profile, timeout=timeout)

    async with AsyncExitStack() as stack:
        try:
            await stack.enter_async_context(conn)
            session = await negotiate(conn, profile=profile, timeout=timeout)
        except NegotiationError as exc:
            raise RunFailed(str(exc), exc.evidence, _stderr(conn)) from exc
        except TransportError as exc:
            raise RunFailed(str(exc), [], _stderr(conn)) from exc
        inventory = await collect_inventory(session, timeout=timeout)
        session.allowed_tools = policy.allowed(inventory.tools, conn.kind)
        ctx = Context(
            session=session,
            inventory=inventory,
            fuzz_budget=fuzz_budget,
            reconnect=reconnect,
            judge=judge,
            pins=pins,
        )
        outcomes = await run_checks(ctx, [c for c in selected if not c.late])
        outcomes += await run_checks(ctx, [c for c in selected if c.late])
    # The connection is closed now; some checks look at how the server shut down.
    outcomes += await run_checks(ctx, selected, after_close=True)
    if official is not None and target.url is not None:
        version = session.negotiation.version
        if version not in (LATEST_MODERN, LATEST_LEGACY):
            version = LATEST_LEGACY if session.era is Era.LEGACY else LATEST_MODERN
        outcomes += await run_official(
            target.url, version=version, package=official.package, timeout=official.timeout
        )
    outcomes.sort(key=lambda outcome: outcome.check_id)
    return Report(
        tool_version=__version__,
        target=target.describe(),
        transport=conn.kind,
        negotiation=session.negotiation,
        inventory=inventory,
        outcomes=outcomes,
        calls=dict(conn.calls),
        tool_calls=dict(session.tool_calls),
        sandbox=sandbox.describe(target.command) if sandboxed and target.command else None,
        stderr_tail=_stderr(conn),
        judge=judge.summary() if judge is not None else None,
        official_ran=official is not None and target.url is not None,
    )


def _connect(target: Target, sandbox: SandboxSpec | None) -> StdioConnection | HttpConnection:
    if target.command is not None and sandbox is not None:
        try:
            return SandboxedStdioConnection(target.command, sandbox)
        except ValueError as exc:  # no image for this command
            raise RunFailed(str(exc)) from exc
    if target.command is not None:
        return StdioConnection(target.command)
    return HttpConnection(target.url or "", headers=target.headers)


def _stderr(conn: Connection) -> str:
    tail = getattr(conn, "stderr_tail", "")
    return tail if isinstance(tail, str) else ""
