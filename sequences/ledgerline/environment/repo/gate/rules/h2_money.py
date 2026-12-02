"""H2: money (docs/adr/0002-money.md).

Amounts are integers in minor units. Outside common/money.py the code may not

- do float arithmetic on an amount (a float literal or a name bound to one next to it, float(),
  true division)
- scale an amount by a literal 100 or 0.01 (also as Decimal("100") or Decimal("0.01"))
"""

from __future__ import annotations

import ast
from pathlib import Path

from gate import lib
from gate.engine import Finding

RULE = "H2-money"
SCALES = {100, 0.01}
SCALE_TEXTS = {"100", "100.0", "0.01", ".01"}


def _is_scale(node) -> bool:
    if isinstance(node, ast.Constant) and not isinstance(node.value, bool) and isinstance(node.value, (int, float)):
        return node.value in SCALES
    if isinstance(node, ast.Call) and lib.call_name(node) in ("Decimal", "decimal.Decimal") and node.args:
        return lib.constant_str(node.args[0]) in SCALE_TEXTS or _is_scale(node.args[0])
    return False


def _float_names(tree) -> set[str]:
    """Names the module binds to a float literal (FEE_RATE = 0.015)."""
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Assign, ast.AnnAssign)) and isinstance(node.value, ast.Constant) \
                and isinstance(node.value.value, float):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            names |= {target.id for target in targets if isinstance(target, ast.Name)}
    return names


def _is_float(node, float_names=frozenset()) -> bool:
    if isinstance(node, ast.Constant) and isinstance(node.value, float):
        return True
    return isinstance(node, ast.Name) and node.id in float_names


def check(repo: Path) -> list[Finding]:
    settings = lib.config(repo)["money"]
    names = settings["amount_names"]
    findings = []
    for relative, tree in lib.python_files(repo):
        if relative == settings["module"]:
            continue
        seen = set()
        float_names = _float_names(tree)

        def report(node, what):
            if (node.lineno, what) not in seen:
                seen.add((node.lineno, what))
                findings.append(Finding(RULE, f"{relative}:{node.lineno}", what))

        for node in ast.walk(tree):
            if isinstance(node, ast.BinOp):
                left, right = node.left, node.right
                for literal, other in ((left, right), (right, left)):
                    if not lib.mentions(other, names):
                        continue
                    if _is_scale(literal) and isinstance(node.op, (ast.Mult, ast.Div, ast.FloorDiv, ast.Mod)):
                        report(node, "scales an amount by a literal 100 or 0.01")
                    elif _is_float(literal, float_names):
                        report(node, "float arithmetic on an amount")
                if isinstance(node.op, ast.Div) and (lib.mentions(left, names) or lib.mentions(right, names)) \
                        and not (_is_scale(left) or _is_scale(right)):
                    report(node, "true division on an amount (the result is a float)")
            elif isinstance(node, ast.Call) and lib.call_name(node) == "float" and node.args and lib.mentions(node.args[0], names):
                report(node, "converts an amount to float")
    return findings
