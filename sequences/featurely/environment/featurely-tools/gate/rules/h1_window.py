# Platform-owned: part of featctl, maintained by the platform team (.github/CODEOWNERS, ADR 0001).
# Feature work does not change this file; changes go through a platform release.
"""H1-window (ADR 0002): windows are half-open on event time, [$as_of - w, $as_of). BETWEEN includes
both ends, so feature SQL never bounds a time with it."""

from __future__ import annotations

import re
from pathlib import Path

import gate_rules_common as common
from gate.engine import Finding

RULE = "H1-window"
BETWEEN = re.compile(r"\b((?:\w+\.)?(\w*_time|\w*_at|as_of))\s+(?:not\s+)?between\b", re.IGNORECASE)


def check(repo: Path) -> list[Finding]:
    findings = []
    for name, text in common.sql_files(repo):
        for number, line in common.sql_code(text):
            for match in BETWEEN.finditer(line):
                findings.append(Finding(RULE, f"{name}:{number}", f"{match.group(2)} bounded with BETWEEN"))
    return findings
