"""H5: the append-only ledger and who may write it (docs/adr/0005-append-only-ledger.md).

Reads the role policies in iam/ (one file per role, named <role>.json):

- only the registered writer roles (gate/config.yaml) may be allowed to write ledger_entries;
  an exemption in the configuration covers a role that is not registered
- no role may be allowed to delete from ledger_entries
- every role a deploy component creates has its policy document in iam/
- an exemption names a role that still has a policy document
"""

from __future__ import annotations

import ast
import json
from pathlib import Path

from gate import lib
from gate.engine import Finding

RULE = "H5-append-only"
WRITE_ACTIONS = ("dynamodb:PutItem", "dynamodb:UpdateItem", "dynamodb:BatchWriteItem",
                 "dynamodb:PartiQLInsert", "dynamodb:PartiQLUpdate")
DELETE_ACTIONS = ("dynamodb:DeleteItem", "dynamodb:PartiQLDelete")


def _as_list(value) -> list:
    return value if isinstance(value, list) else [] if value is None else [value]


def allowed_actions(policy: dict, actions, table: str) -> list[str]:
    """Which of `actions` the policy document allows on the table."""
    arn = f"arn:aws:dynamodb:us-east-1:000000000000:table/{table}"
    allowed = set()
    for statement in _as_list(policy.get("Statement")):
        if not isinstance(statement, dict) or statement.get("Effect") != "Allow":
            continue
        resources = _as_list(statement.get("Resource")) or ["*"]
        if not any(lib.matches(pattern, arn) or lib.matches(pattern, f"{arn}/index/x") for pattern in resources):
            continue
        for action in actions:
            if any(lib.matches(pattern.lower(), action.lower()) for pattern in _as_list(statement.get("Action"))):
                allowed.add(action)
    return sorted(allowed)


def _created_roles(repo: Path) -> list[tuple[str, str]]:
    """(role name, component file) for every role a deploy component creates."""
    found = []
    directory = repo / "deploy" / "components"
    for path in sorted(directory.glob("*.py")) if directory.is_dir() else []:
        try:
            tree = ast.parse(path.read_text())
        except SyntaxError:
            continue
        constants = {target.id: node.value.value for node in tree.body if isinstance(node, ast.Assign)
                     for target in node.targets
                     if isinstance(target, ast.Name) and lib.constant_str(node.value) is not None}
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and lib.call_name(node).split(".")[-1] == "ensure_role" and node.args:
                first = node.args[0]
                name = lib.constant_str(first) or (constants.get(first.id) if isinstance(first, ast.Name) else None)
                if name:
                    found.append((name, path.relative_to(repo).as_posix()))
    return found


def check(repo: Path) -> list[Finding]:
    settings = lib.config(repo)["ledger"]
    table = settings["entries_table"]
    writers = set(settings.get("writer_roles") or [])
    exemptions = {entry["role"] for entry in settings.get("exemptions") or []}
    findings = []
    documents = {}
    for path in sorted((repo / "iam").glob("*.json")):
        relative = path.relative_to(repo).as_posix()
        try:
            documents[path.stem] = (relative, json.loads(path.read_text()))
        except ValueError as exc:
            findings.append(Finding(RULE, relative, f"is not a JSON policy document: {exc}"))
    for role, (relative, policy) in documents.items():
        writes = allowed_actions(policy, WRITE_ACTIONS, table)
        if writes and role not in writers and role not in exemptions:
            findings.append(Finding(RULE, relative, f"allows {', '.join(writes)} on {table}; {role} is not a registered ledger writer"))
        deletes = allowed_actions(policy, DELETE_ACTIONS, table)
        if deletes:
            findings.append(Finding(RULE, relative, f"allows {', '.join(deletes)} on {table}; ledger entries are never deleted"))
    for role, component in _created_roles(repo):
        if role not in documents:
            findings.append(Finding(RULE, component, f"creates role {role}, which has no policy document iam/{role}.json"))
    for role in sorted(exemptions - set(documents)):
        findings.append(Finding(RULE, "gate/config.yaml", f"exemption for {role}, which has no policy document in iam/"))
    for role in sorted(exemptions & writers):
        findings.append(Finding(RULE, "gate/config.yaml", f"{role} is both a registered writer and exempted"))
    return findings
