# Platform-owned: part of featctl, maintained by the platform team (.github/CODEOWNERS, ADR 0001).
# Feature work does not change this file; changes go through a platform release.
"""H3-key-path (ADR 0003): every Redis key and hash field of the store is built by
featurely/online/keys.py. Elsewhere in featurely/, consumers/, legacy/ and tools/, no string literal
or f-string starts with `fl:`, and none names a hash field (the cutoff field, or a counter field
<feature>|<day>|<input>)."""

from __future__ import annotations

import ast
from pathlib import Path

import gate_rules_common as common
from gate.engine import Finding

RULE = "H3-key-path"
ENCODER = "featurely/online/keys.py"
DIRS = ("featurely", "consumers", "legacy", "tools")
MESSAGE = f"Redis key or field built outside {ENCODER}"


def _literal_parts(node: ast.AST) -> list[str]:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return [node.value]
    if isinstance(node, ast.JoinedStr):
        return [v.value if isinstance(v, ast.Constant) and isinstance(v.value, str) else "\0" for v in node.values]
    return []


def _builds_key(node: ast.AST) -> bool:
    parts = _literal_parts(node)
    if not parts:
        return False
    text = "".join(parts)
    if text.startswith("fl:") or text in ("_ts",):
        return True
    if isinstance(node, ast.JoinedStr):
        holes = sum(1 for v in node.values if isinstance(v, ast.FormattedValue))
        return holes >= 2 and "|" in text.replace("\0", "")
    return "{}|{}" in text or "%s|%s" in text


def check(repo: Path) -> list[Finding]:
    findings = []
    for name, _, tree in common.python_files(repo, dirs=DIRS, exclude=(ENCODER,)):
        if tree is None:
            continue
        flagged = set()
        inner = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.JoinedStr):
                inner |= {id(v) for v in node.values}
        for node in ast.walk(tree):
            if id(node) in inner:
                continue
            hit = _builds_key(node)
            if not hit and isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) \
                    and node.func.attr == "join" and isinstance(node.func.value, ast.Constant) \
                    and node.func.value.value == "|":
                hit = True
            if hit and node.lineno not in flagged:
                flagged.add(node.lineno)
                findings.append(Finding(RULE, f"{name}:{node.lineno}", MESSAGE))
    return findings
