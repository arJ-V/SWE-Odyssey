"""H3: an asset's state changes only through common/assets.py:transition().

Catalog writes live in common/. Nothing else writes to DynamoDB, and inside common/ only
transition() (and create(), for an asset's first state) writes `state`. transition() must keep
its condition on `version`.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

from gate.engine import Finding
from gate.rules import _scan

RULE = "H3-transitions"
ASSETS_MODULE = "common/assets.py"
WRITES = ("put_item", "update_item", "delete_item", "batch_write_item", "transact_write_items",
          "execute_statement", "batch_execute_statement", "execute_transaction", "batch_writer")
STATE_WRITERS = ("transition", "create")
STATE_WORD = re.compile(r"(?<![A-Za-z0-9_])#?state(?![A-Za-z0-9_])")


def _write_calls(node: ast.AST) -> list[ast.Call]:
    return [n for n in ast.walk(node) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
            and n.func.attr in WRITES]


def _declared_states(module: ast.AST) -> set[str]:
    for node in getattr(module, "body", []):
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "STATES" for t in node.targets):
            return set(_scan.strings(node.value))
    return set()


def check(repo: Path) -> list[Finding]:
    findings: list[Finding] = []
    assets_module = _scan.tree(repo / ASSETS_MODULE)
    states = _declared_states(assets_module) if assets_module else set()
    if not states:
        findings.append(Finding(RULE, ASSETS_MODULE, "does not declare STATES"))
    for path in _scan.python_files(repo):
        name = path.relative_to(repo).as_posix()
        module = _scan.tree(path)
        if module is None:
            continue
        if not name.startswith("common/"):
            for call in _write_calls(module):
                findings.append(Finding(RULE, _scan.rel(repo, path, call),
                                        f"calls {call.func.attr}: catalog writes belong in common/"))
        else:
            for function in [n for n in ast.walk(module) if isinstance(n, ast.FunctionDef)]:
                if not _write_calls(function):
                    continue
                writes_state = any(STATE_WORD.search(text) for text in _scan.strings(function))
                if writes_state and not (name == ASSETS_MODULE and function.name in STATE_WRITERS):
                    findings.append(Finding(RULE, _scan.rel(repo, path, function),
                                            f"{function.name}() writes an asset's state outside transition()"))
        for call in [n for n in ast.walk(module) if isinstance(n, ast.Call)]:
            target = call.func.attr if isinstance(call.func, ast.Attribute) else getattr(call.func, "id", "")
            if target == "transition" and len(call.args) >= 2 and isinstance(call.args[1], ast.Constant):
                if states and call.args[1].value not in states:
                    findings.append(Finding(RULE, _scan.rel(repo, path, call),
                                            f"moves an asset to {call.args[1].value!r}, which is not a declared state"))
    if assets_module:
        transition = next((n for n in ast.walk(assets_module)
                           if isinstance(n, ast.FunctionDef) and n.name == "transition"), None)
        source = ast.unparse(transition) if transition else ""
        if "ConditionExpression" not in source or "version" not in source:
            findings.append(Finding(RULE, ASSETS_MODULE, "transition() does not write with a condition on version"))
        for node in ast.walk(assets_module):
            if isinstance(node, ast.AnnAssign) and getattr(node.target, "id", "") == "TRANSITIONS" or (
                    isinstance(node, ast.Assign) and any(getattr(t, "id", "") == "TRANSITIONS" for t in node.targets)):
                for state in _scan.strings(node.value):
                    if states and state not in states:
                        findings.append(Finding(RULE, _scan.rel(repo, repo / ASSETS_MODULE, node),
                                                f"TRANSITIONS names {state!r}, which is not a declared state"))
    return findings
