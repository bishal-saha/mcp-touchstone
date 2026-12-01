"""A stable identity for a finding, so the same problem is recognised from one run to the next.

Used by the baseline file (known / new / stale findings) and by SARIF (GitHub matches alerts
across runs with it). Numbers and whitespace are normalised away, because they change between
runs without the problem changing: ports in URLs, timings, counts.
"""

from __future__ import annotations

import hashlib
import re

from mcp_touchstone.checks import Finding

_NUMBER = re.compile(r"\d+")
_SPACE = re.compile(r"\s+")


def normalise(message: str) -> str:
    return _SPACE.sub(" ", _NUMBER.sub("#", message)).strip()


def fingerprint(finding: Finding) -> str:
    text = f"{finding.check_id}\n{normalise(finding.message)}"
    return hashlib.sha256(text.encode("utf-8", "replace")).hexdigest()[:32]
