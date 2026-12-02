"""H2: object keys are built and taken apart only in common/keys.py."""

from __future__ import annotations

import ast
import re
from pathlib import Path

from gate.engine import Finding
from gate.rules import _scan

RULE = "H2-keys"
KEYS_MODULE = "common/keys.py"
# a key starts with the root; "/tenants/..." with a leading slash is a URL path, not a key
KEY_ROOT = re.compile(r"(?<![/\w])tenants/")
KEYISH = re.compile(r"(key|prefix)", re.IGNORECASE)


def _pieces(node: ast.AST) -> tuple[list[str], list[str]]:
    """(literal pieces, source of the non-literal pieces) of an f-string or a `+` chain."""
    if isinstance(node, ast.JoinedStr):
        literal = [v.value for v in node.values if isinstance(v, ast.Constant) and isinstance(v.value, str)]
        dynamic = [ast.unparse(v.value) for v in node.values if isinstance(v, ast.FormattedValue)]
        return literal, dynamic
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        literal, dynamic = [], []
        for side in (node.left, node.right):
            if isinstance(side, ast.Constant) and isinstance(side.value, str):
                literal.append(side.value)
            elif isinstance(side, (ast.JoinedStr, ast.BinOp)):
                more_literal, more_dynamic = _pieces(side)
                literal += more_literal
                dynamic += more_dynamic
            else:
                dynamic.append(ast.unparse(side))
        return literal, dynamic
    return [], []


def check(repo: Path) -> list[Finding]:
    findings: list[Finding] = []
    for path in _scan.python_files(repo):
        if path.relative_to(repo).as_posix() == KEYS_MODULE:
            continue
        module = _scan.tree(path)
        if module is None:
            continue
        docstrings = {id(node.body[0].value) for node in ast.walk(module)
                      if isinstance(node, (ast.Module, ast.FunctionDef, ast.ClassDef)) and node.body
                      and isinstance(node.body[0], ast.Expr) and isinstance(node.body[0].value, ast.Constant)}
        flagged: set[int] = set()
        for node in ast.walk(module):
            line = getattr(node, "lineno", None)
            if line in flagged:
                continue
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docstrings:
                if KEY_ROOT.search(node.value):
                    flagged.add(line)
                    findings.append(Finding(RULE, _scan.rel(repo, path, node), "spells out an object key"))
            elif isinstance(node, (ast.JoinedStr, ast.BinOp)):
                literal, dynamic = _pieces(node)
                if any("/" in piece for piece in literal) and any(KEYISH.search(source) for source in dynamic):
                    flagged.add(line)
                    findings.append(Finding(RULE, _scan.rel(repo, path, node),
                                            "assembles an object key from parts"))
    return findings
