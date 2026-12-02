"""H1: every write to the table goes through an entity class in model/ (docs/adr/0001-single-table.md)."""

from __future__ import annotations

import ast
from pathlib import Path

from gate import source
from gate.engine import Finding

RULE = "H1-entity-writes"
RAW_WRITES = {"put_item", "update_item", "delete_item", "batch_write_item", "transact_write_items", "batch_writer",
              "execute_statement", "batch_execute_statement", "execute_transaction"}
TABLE_WRITES = {"put", "update", "delete", "batch_put"}
ROOTS = ("services", "common", "projections", "tools", "deploy", "bin/gridctl")


def check(repo: Path) -> list[Finding]:
    findings = []
    for path in source.python_files(repo, *ROOTS):
        tree = source.parse(path)
        if tree is None:
            findings.append(Finding(RULE, source.rel(repo, path), "is not parseable Python"))
            continue
        for node in ast.walk(tree):
            if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)):
                continue
            where = f"{source.rel(repo, path)}:{node.lineno}"
            if node.func.attr in RAW_WRITES:
                findings.append(Finding(RULE, where, f"calls {node.func.attr}() outside model/"))
            elif node.func.attr in TABLE_WRITES and isinstance(node.func.value, ast.Name) and node.func.value.id == "table":
                findings.append(Finding(RULE, where, f"calls table.{node.func.attr}() outside model/ instead of an entity class"))
    return findings
