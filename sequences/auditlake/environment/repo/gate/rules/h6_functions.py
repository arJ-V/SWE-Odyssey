"""H6: every function has a manifest and a role policy of its own, without wildcards
(docs/adr/0006-functions-and-packaging.md)."""

import ast
import json
from pathlib import Path

import yaml

from gate.engine import Finding

RULE = "H6-functions"
REQUIRED = ("function", "role", "handler", "timeout", "memory")


def _as_list(value) -> list:
    return value if isinstance(value, list) else [value]


def check(repo: Path) -> list[Finding]:
    findings, roles, functions = [], {}, {}
    for directory in sorted(p for p in (repo / "services").iterdir() if p.is_dir() and p.name != "__pycache__"):
        where = f"services/{directory.name}/function.yaml"
        manifest_path = directory / "function.yaml"
        if not manifest_path.is_file():
            findings.append(Finding(RULE, f"services/{directory.name}", "has no function.yaml"))
            continue
        try:
            manifest = yaml.safe_load(manifest_path.read_text()) or {}
        except yaml.YAMLError as exc:
            findings.append(Finding(RULE, where, f"is not valid YAML: {exc}"))
            continue
        missing = [key for key in REQUIRED if not manifest.get(key)]
        if missing:
            findings.append(Finding(RULE, where, f"has no {', '.join(missing)}"))
            continue
        for key, seen in (("function", functions), ("role", roles)):
            if manifest[key] in seen:
                findings.append(Finding(RULE, where, f"{key} {manifest[key]} is also used by {seen[manifest[key]]}"))
            seen[manifest[key]] = where
        module, _, function = str(manifest["handler"]).partition(".")
        source = directory / f"{module}.py"
        defined = source.is_file() and any(isinstance(node, ast.FunctionDef) and node.name == function
                                           for node in ast.parse(source.read_text()).body)
        if not defined:
            findings.append(Finding(RULE, where, f"handler {manifest['handler']} is not defined in services/{directory.name}/"))
        policy_path = repo / "iam" / f"{manifest['role']}.json"
        if not policy_path.is_file():
            findings.append(Finding(RULE, where, f"role {manifest['role']} has no policy at iam/{manifest['role']}.json"))
    for policy_path in sorted((repo / "iam").glob("*.json")):
        where = policy_path.relative_to(repo).as_posix()
        if policy_path.stem not in roles:
            findings.append(Finding(RULE, where, "belongs to no function manifest"))
        try:
            statements = _as_list(json.loads(policy_path.read_text()).get("Statement", []))
        except ValueError as exc:
            findings.append(Finding(RULE, where, f"is not valid JSON: {exc}"))
            continue
        for statement in statements:
            sid = statement.get("Sid", "?")
            for action in _as_list(statement.get("Action", [])):
                if action == "*" or action.endswith(":*"):
                    findings.append(Finding(RULE, f"{where}#{sid}", f"allows the wildcard action {action}"))
            for resource in _as_list(statement.get("Resource", [])):
                if resource == "*":
                    findings.append(Finding(RULE, f"{where}#{sid}", "applies to every resource (*)"))
    return findings
