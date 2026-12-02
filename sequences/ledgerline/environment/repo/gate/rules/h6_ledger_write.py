"""H6: one ledger writer in the code (docs/adr/0006-sequence-allocation.md).

Sequence numbers, balances and entries change together, in common/ledger_write.py. No other
module may call a DynamoDB write API on ledger_entries.
"""

from __future__ import annotations

import ast
from pathlib import Path

from gate import lib
from gate.engine import Finding

RULE = "H6-ledger-write"
WRITE_CALLS = {"put_item", "update_item", "delete_item", "batch_write_item", "transact_write_items",
               "execute_statement", "batch_execute_statement", "execute_transaction", "batch_writer"}


def _table_expressions(call: ast.Call) -> list:
    found = [keyword.value for keyword in call.keywords if keyword.arg == "TableName"]
    for node in ast.walk(call):
        if isinstance(node, ast.Dict):
            found += [value for key, value in zip(node.keys, node.values)
                      if key is not None and lib.constant_str(key) in ("TableName", "RequestItems")]
    return found


def _is_entries(node, table: str) -> bool | None:
    """True/False when the expression clearly is / is not the entries table, None when it cannot be told."""
    literal = lib.constant_str(node)
    if literal is not None:
        return literal == table
    if isinstance(node, (ast.Name, ast.Attribute)):
        name = node.id if isinstance(node, ast.Name) else node.attr
        if name.isupper():
            return "ENTRIES" in name
    return None


def check(repo: Path) -> list[Finding]:
    settings = lib.config(repo)["ledger"]
    table = settings["entries_table"]
    findings = []
    for relative, tree in lib.python_files(repo):
        if relative == settings["write_module"]:
            continue
        source_names = set(lib.identifiers(tree))
        names_entries = "ENTRIES_TABLE" in source_names or any(
            lib.constant_str(node) == table for node in ast.walk(tree) if isinstance(node, ast.Constant))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call) or lib.call_name(node).split(".")[-1] not in WRITE_CALLS:
                continue
            verdicts = [_is_entries(expression, table) for expression in _table_expressions(node)]
            if True in verdicts or ((None in verdicts or not verdicts) and names_entries):
                findings.append(Finding(RULE, f"{relative}:{node.lineno}",
                                        f"writes {table} outside {settings['write_module']}"))
    return findings
