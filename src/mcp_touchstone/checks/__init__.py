"""Checks: small classes that look at a session and report findings.

Every check declares an id (``MCP-<SUITE>-<NNN>``), the spec section it enforces, the eras and
transports it applies to, and a default severity. Severity convention: breaking a spec **MUST** is
``HIGH``, a **SHOULD** is ``MEDIUM``, advice is ``LOW``, information is ``INFO``. ``CRITICAL`` is
kept for security findings that expose data or let an attacker act.

The runner never crashes on a broken check: an exception becomes an ``ERROR`` outcome.
"""

from __future__ import annotations

import re
from abc import ABC, abstractmethod
from collections.abc import Callable, Iterable
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass, field
from enum import IntEnum, StrEnum
from pathlib import Path
from typing import ClassVar

from mcp_touchstone.inventory import Inventory
from mcp_touchstone.judge import Judge
from mcp_touchstone.protocol import Era
from mcp_touchstone.session import Session

CHECK_ID = re.compile(r"MCP-[A-Z]{3,4}-\d{3}")
ALL_ERAS = frozenset(Era)
ALL_TRANSPORTS = frozenset({"stdio", "http"})


class Severity(IntEnum):
    INFO = 0
    LOW = 1
    MEDIUM = 2
    HIGH = 3
    CRITICAL = 4

    @property
    def label(self) -> str:
        return self.name.lower()


class Status(StrEnum):
    PASSED = "passed"
    FAILED = "failed"
    SKIPPED = "skipped"
    ERROR = "error"


@dataclass(frozen=True)
class Finding:
    check_id: str
    severity: Severity
    message: str
    evidence: str = ""
    # Why this finding is accepted (an [[ignore]] in the config file, or a known one in the
    # baseline): it is still reported, but never fails the run.
    accepted: str | None = None


@dataclass
class Outcome:
    check_id: str
    title: str
    suite: str
    status: Status
    findings: list[Finding] = field(default_factory=list)
    reason: str = ""


class NotApplicable(Exception):
    """Raised by a check that has nothing to test on this server; the outcome is SKIPPED.

    A check must never report PASSED when it did not test anything: a green result for a test that
    never ran is false assurance.
    """


@dataclass
class Context:
    """Everything a check may look at."""

    session: Session
    inventory: Inventory
    fuzz_budget: int = 200  # most tools/call requests MCP-ROB-002 may send in one run
    # Opens a second, independent session to the same server (MCP-SEC-003); None in unit tests.
    reconnect: Callable[[], AbstractAsyncContextManager[Session]] | None = None
    judge: Judge | None = None  # decides weak MCP-SEC-001 signals (--judge)
    pins: Path | None = None  # trust-on-first-use tool pins (MCP-SEC-003, --pins)


class Check(ABC):
    id: ClassVar[str]
    title: ClassVar[str]
    suite: ClassVar[str]
    severity: ClassVar[Severity]
    spec_ref: ClassVar[str]
    eras: ClassVar[frozenset[Era]] = ALL_ERAS
    transports: ClassVar[frozenset[str]] = ALL_TRANSPORTS
    # True: runs after the connection is closed (e.g. to see how the server shut down).
    after_close: ClassVar[bool] = False
    # True: calls tools or stresses the server, so it runs after every other check: a crash it
    # causes cannot hide the other results.
    late: ClassVar[bool] = False
    # OWASP MCP Top 10 (2025, beta) identifiers this check relates to, e.g. ("MCP03",): SARIF tags.
    owasp: ClassVar[tuple[str, ...]] = ()
    # How often a finding is a real problem: "high" for rule checks, lower for heuristics (SARIF).
    precision: ClassVar[str] = "high"

    @abstractmethod
    async def run(self, ctx: Context) -> list[Finding]:
        """Return one finding per problem; an empty list means the check passed."""

    def finding(
        self, message: str, evidence: str = "", severity: Severity | None = None
    ) -> Finding:
        return Finding(
            self.id, severity if severity is not None else self.severity, message, evidence
        )


REGISTRY: dict[str, type[Check]] = {}


def register[C: type[Check]](cls: C) -> C:
    """Class decorator that adds a check to the registry."""
    if not CHECK_ID.fullmatch(cls.id):
        raise ValueError(f"check id {cls.id!r} must look like MCP-CONF-001")
    if cls.id in REGISTRY:
        raise ValueError(f"duplicate check id {cls.id}")
    REGISTRY[cls.id] = cls
    return cls


def all_checks() -> list[type[Check]]:
    # Importing the suite modules runs their @register decorators.
    from mcp_touchstone.checks import (  # noqa: F401
        conformance,
        deprecation,
        failure,
        robustness,
        schema,
        security,
        security_http,
        transport,
    )

    return [REGISTRY[check_id] for check_id in sorted(REGISTRY)]


def suites() -> list[str]:
    return sorted({check.suite for check in all_checks()})


def select_checks(only: Iterable[str] | None = None) -> list[type[Check]]:
    """All checks, or only those in the named suites. Unknown names raise ValueError."""
    checks = all_checks()
    if not only:
        return checks
    wanted = set(only)
    unknown = wanted - set(suites())
    if unknown:
        raise ValueError(
            f"unknown suite(s): {', '.join(sorted(unknown))}; choose from {', '.join(suites())}"
        )
    return [check for check in checks if check.suite in wanted]


def _skip_reason(check: type[Check], ctx: Context) -> str | None:
    era = ctx.session.era
    if era not in check.eras:
        return f"does not apply to {era.value} servers"
    kind = ctx.session.conn.kind
    if kind not in check.transports:
        return f"does not apply to the {kind} transport"
    return None


async def run_checks(
    ctx: Context, checks: Iterable[type[Check]], *, after_close: bool = False
) -> list[Outcome]:
    """Run the checks whose ``after_close`` matches; the rest are left for the other pass."""
    outcomes: list[Outcome] = []
    for check in checks:
        if check.after_close is not after_close:
            continue
        outcome = Outcome(check.id, check.title, check.suite, Status.PASSED)
        reason = _skip_reason(check, ctx)
        if reason is not None:
            outcome.status, outcome.reason = Status.SKIPPED, reason
        else:
            try:
                outcome.findings = await check().run(ctx)
            except NotApplicable as skip:
                outcome.status, outcome.reason = Status.SKIPPED, str(skip)
                outcomes.append(outcome)
                continue
            except Exception as exc:  # a broken check must not stop the run
                outcome.status, outcome.reason = Status.ERROR, f"{type(exc).__name__}: {exc}"
            else:
                outcome.status = Status.FAILED if outcome.findings else Status.PASSED
        outcomes.append(outcome)
    return outcomes
