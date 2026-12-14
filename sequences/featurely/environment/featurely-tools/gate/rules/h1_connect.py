# Platform-owned: part of featctl, maintained by the platform team (.github/CODEOWNERS, ADR 0001).
# Feature work does not change this file; changes go through a platform release.
"""H1-connect (ADR 0002): DuckDB is opened only through featurely.offline.db.connect(), which sets the
session zone to UTC and the DuckDB home."""

from __future__ import annotations

import ast
from pathlib import Path

import gate_rules_common as common
from gate.engine import Finding

RULE = "H1-connect"
HOUSE = "featurely/offline/db.py"


def check(repo: Path) -> list[Finding]:
    findings = []
    for name, _, tree in common.python_files(repo, exclude=(HOUSE,)):
        if tree is None:
            continue
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module == "duckdb":
                imported |= {alias.asname or alias.name for alias in node.names if alias.name == "connect"}
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            direct = isinstance(func, ast.Attribute) and func.attr == "connect" \
                and isinstance(func.value, ast.Name) and func.value.id == "duckdb"
            bare = isinstance(func, ast.Name) and func.id in imported
            if direct or bare:
                findings.append(Finding(RULE, f"{name}:{node.lineno}", f"duckdb.connect outside {HOUSE}"))
    return findings
