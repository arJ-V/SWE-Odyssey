"""Finds the audit calls in the services' source, for the rules that check them.

An audit call is `audit.emit("<type>", <tenant>, name=value, ...)` or `audit.log(...)` (also when
`emit`, `log` and `pii` are imported by name from common.audit).
"""

from __future__ import annotations

import ast
import dataclasses
from pathlib import Path

CONTROL = {"at", "tenant"}


@dataclasses.dataclass
class AuditCall:
    path: str
    line: int
    function: str               # "emit" or "log"
    event_type: str | None      # None when the first argument is not a string literal
    fields: dict                # field name -> True when the value is a pii(...) call
    dynamic: bool               # the call passes **fields


def _is(node: ast.AST, name: str) -> bool:
    func = getattr(node, "func", None)
    if isinstance(func, ast.Attribute):
        return func.attr == name and isinstance(func.value, ast.Name) and func.value.id == "audit"
    return isinstance(func, ast.Name) and func.id == name


def service_files(repo: Path) -> list[Path]:
    return sorted(p for p in (repo / "services").rglob("*.py") if "__pycache__" not in p.parts)


def audit_calls(repo: Path) -> list[AuditCall]:
    found = []
    for path in service_files(repo):
        source = path.read_text()
        if "audit" not in source:
            continue
        for node in ast.walk(ast.parse(source)):
            if not isinstance(node, ast.Call):
                continue
            function = next((name for name in ("emit", "log") if _is(node, name)), None)
            if function is None or (isinstance(node.func, ast.Name) and "common.audit" not in source
                                    and "from common import audit" not in source):
                continue
            first = node.args[0] if node.args else None
            event_type = first.value if isinstance(first, ast.Constant) and isinstance(first.value, str) else None
            fields = {kw.arg: isinstance(kw.value, ast.Call) and _is(kw.value, "pii")
                      for kw in node.keywords if kw.arg and kw.arg not in CONTROL}
            found.append(AuditCall(path.relative_to(repo).as_posix(), node.lineno, function, event_type, fields,
                                   any(kw.arg is None for kw in node.keywords)))
    return found
