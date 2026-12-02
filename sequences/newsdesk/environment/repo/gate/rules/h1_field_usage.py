"""H1: consumers read only the fields model/fields.yaml lets them read. The Lambda runtime cannot
parse the registry, so the indexer and the mailer name fields in code, and this rule holds that
code to the registry."""

import ast
from pathlib import Path

from gate import source
from gate.engine import Finding

RULE = "H1-field-usage"

FIELDS = "model/fields.yaml"
# service directory -> (the registry column that governs it, the values that allow reading)
CONSUMERS = {
    "services/indexer": ("index", ("yes", "boost")),
    "services/mailer": ("mail", ("yes",)),
}


def _text(value) -> str:
    return {True: "yes", False: "no"}.get(value, value) if isinstance(value, bool) else str(value)


def keys_read(tree: ast.AST) -> list[tuple[str, int]]:
    """String keys used as x["key"] or x.get("key"), as (key, line)."""
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Subscript) and isinstance(node.slice, ast.Constant) and isinstance(node.slice.value, str):
            found.append((node.slice.value, node.lineno))
        elif (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "get"
              and node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str)):
            found.append((node.args[0].value, node.lineno))
    return found


def check(repo: Path) -> list[Finding]:
    findings = []
    fields = (source.load_yaml(repo / FIELDS) or {}).get("fields") or {}
    for directory, (column, allowed) in CONSUMERS.items():
        for path in source.python_files(repo, directory):
            tree = source.tree(path)
            if tree is None:
                continue
            for key, line in keys_read(tree):
                if key in fields and _text((fields[key] or {}).get(column, "no")) not in allowed:
                    findings.append(Finding(RULE, f"{source.rel(repo, path)}:{line}",
                                            f"reads field {key!r}, which {FIELDS} declares {column}: "
                                            f"{_text((fields[key] or {}).get(column, 'no'))}"))
    return findings
