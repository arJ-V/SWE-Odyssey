# Platform-owned: part of featctl, maintained by the platform team (.github/CODEOWNERS, ADR 0001).
# Feature work does not change this file; changes go through a platform release.
"""H1-known-at (ADR 0002): feature SQL reads the known_* relations (what had landed by the cutoff),
never the staging views or the raw tables."""

from __future__ import annotations

import re
from pathlib import Path

import gate_rules_common as common
from gate.engine import Finding

RULE = "H1-known-at"
DIRECT = re.compile(r"\b((?:stg|raw)\s*\.\s*\w+)", re.IGNORECASE)


def check(repo: Path) -> list[Finding]:
    findings = []
    for name, text in common.sql_files(repo):
        for number, line in common.sql_code(text):
            for match in DIRECT.finditer(line):
                relation = re.sub(r"\s+", "", match.group(1))
                findings.append(Finding(RULE, f"{name}:{number}", f"reads {relation}"))
    return findings
