# Platform-owned: part of featctl, maintained by the platform team (.github/CODEOWNERS, ADR 0001).
# Feature work does not change this file; changes go through a platform release.
"""H1-clock (ADR 0002): "now" comes only from featurely.clock. No other code of the system reads the
system clock, and feature SQL never reads the database's clock (a run is a function of its cutoff)."""

from __future__ import annotations

import ast
import re
from pathlib import Path

import gate_rules_common as common
from gate.engine import Finding

RULE = "H1-clock"
CLOCK = "featurely/clock.py"
SQL_CLOCK = re.compile(r"\b(current_date|current_timestamp|current_time|localtimestamp|localtime|"
                       r"transaction_timestamp|get_current_timestamp|get_current_time|now\s*\(|today\s*\()",
                       re.IGNORECASE)


def _call_name(node: ast.Call) -> str | None:
    func = node.func
    if not isinstance(func, ast.Attribute):
        return None
    owner = func.value
    owner_name = owner.attr if isinstance(owner, ast.Attribute) else getattr(owner, "id", None)
    if func.attr in ("now", "utcnow", "today") and owner_name in ("datetime", "date"):
        return f"{owner_name}.{func.attr}()"
    if func.attr in ("time", "time_ns") and owner_name == "time":
        return f"time.{func.attr}()"
    return None


def check(repo: Path) -> list[Finding]:
    findings = []
    for name, _, tree in common.python_files(repo, exclude=(CLOCK,)):
        if tree is None:
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                called = _call_name(node)
                if called:
                    findings.append(Finding(RULE, f"{name}:{node.lineno}", f"{called} outside {CLOCK}"))
    for name, text in common.sql_files(repo):
        for number, line in common.sql_code(text):
            match = SQL_CLOCK.search(line)
            if match:
                word = re.sub(r"\s*\($", "()", match.group(1).lower())
                findings.append(Finding(RULE, f"{name}:{number}", f"{word} in feature SQL"))
    return findings
