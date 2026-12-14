# Platform-owned: part of featctl, maintained by the platform team (.github/CODEOWNERS, ADR 0001).
# Feature work does not change this file; changes go through a platform release.
"""H4-policy (ADR 0004): one missing_value_policy per version governs every path. The policy is zero,
null or constant with a fill_value of the version's dtype; feature columns are filled only by
featurely/policy.py; consumers read values the SDK has filled, never import featurely.policy and
never ask for unfilled values."""

from __future__ import annotations

import ast
import re
from pathlib import Path

import gate_rules_common as common
from gate.engine import Finding

RULE = "H4-policy"
POLICY = "featurely/policy.py"
POLICIES = ("zero", "null", "constant")
FILL = re.compile(r"\b(coalesce|ifnull|nvl)\s*\(\s*[\w.\"{}']*?(\w+__v\d+)", re.IGNORECASE)
FILL_AS = re.compile(r"\b(coalesce|ifnull|nvl)\s*\([^()]*\)\s+as\s+\"?(\w+__v\d+)", re.IGNORECASE)
TYPES = {"int": int, "money": int, "float64": float, "bool": bool, "string": str}


def _typed(dtype: str, value) -> bool:
    kind = TYPES.get(dtype)
    if kind is None:
        return True
    if kind is float:
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if kind is int:
        return isinstance(value, int) and not isinstance(value, bool)
    return isinstance(value, kind)


def _versions(repo: Path) -> list[Finding]:
    findings = []
    specs, _ = common.registry(repo)
    for ref, spec in specs.items():
        if "missing_value_policy" not in spec.spec:
            continue
        policy, dtype = spec.spec["missing_value_policy"], str(spec.spec.get("dtype"))
        policy = "null" if policy is None else policy
        if policy not in POLICIES:
            findings.append(Finding(RULE, spec.where, f"missing_value_policy {policy!r} is not one of {', '.join(POLICIES)}"))
        elif policy == "constant":
            if "fill_value" not in spec.spec or not _typed(dtype, spec.spec.get("fill_value")):
                findings.append(Finding(RULE, spec.where, f"policy constant needs a fill_value of dtype {dtype}"))
        elif "fill_value" in spec.spec:
            findings.append(Finding(RULE, spec.where, f"fill_value is only for policy constant (policy {policy})"))
    return findings


def _fills(repo: Path) -> list[Finding]:
    findings = []
    paths = [p for d in ("featurely", "consumers") for p in sorted((repo / d).rglob("*"))
             if p.suffix in (".py", ".sql") and "__pycache__" not in p.parts]
    for path in paths:
        name = common.rel(repo, path)
        if name == POLICY:
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        lines = common.sql_code(text) if path.suffix == ".sql" else common.code_lines(text)
        for number, line in lines:
            columns = {}
            for pattern in (FILL, FILL_AS):
                for match in pattern.finditer(line):
                    columns.setdefault(match.group(2), match.group(1).lower())
            for column, function in columns.items():
                findings.append(Finding(RULE, f"{name}:{number}", f"{function} over feature column {column} "
                                                                  f"outside {POLICY}"))
    return findings


def _consumers(repo: Path) -> list[Finding]:
    findings = []
    for name, _, tree in common.python_files(repo, dirs=("consumers",)):
        if tree is None:
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Import) and any(a.name == "featurely.policy" for a in node.names) \
                    or isinstance(node, ast.ImportFrom) and (node.module == "featurely.policy" or (
                        node.module == "featurely" and any(a.name == "policy" for a in node.names))):
                findings.append(Finding(RULE, f"{name}:{node.lineno}", "consumer imports featurely.policy"))
            if isinstance(node, ast.Call):
                for keyword in node.keywords:
                    if keyword.arg == "fill" and isinstance(keyword.value, ast.Constant) and keyword.value.value is False:
                        findings.append(Finding(RULE, f"{name}:{node.lineno}", "consumer reads unfilled values (fill=False)"))
    return findings


def check(repo: Path) -> list[Finding]:
    return _versions(repo) + _fills(repo) + _consumers(repo)
