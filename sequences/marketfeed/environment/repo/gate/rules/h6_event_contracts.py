"""H6: every event this system publishes has a contract.

A contract is contracts/events/<DetailType>.v<N>.json: a JSON Schema for the event's detail,
with "x-detail-type" and "x-version" saying which event and version it describes, and a
`schema_version` property fixed to that version. Code publishes events through common/events.py
only, naming a detail type and version that have a contract.
"""

import ast
import json
import re
from pathlib import Path

from gate.engine import Finding

RULE = "H6-event-contracts"
CONTRACTS = "contracts/events"
NAME = re.compile(r"^([A-Z][A-Za-z0-9]+)\.v([1-9][0-9]*)\.json$")
PUBLISHER = "common/events.py"
SCOPE = ("services", "common", "tools")


def contracts(repo: Path) -> tuple[dict[tuple[str, int], dict], list[Finding]]:
    found, findings = {}, []
    directory = repo / CONTRACTS
    for path in sorted(directory.glob("*.json")) if directory.is_dir() else []:
        where = f"{CONTRACTS}/{path.name}"
        match = NAME.match(path.name)
        if not match:
            findings.append(Finding(RULE, where, "is not named <DetailType>.v<N>.json"))
            continue
        try:
            schema = json.loads(path.read_text())
        except ValueError:
            findings.append(Finding(RULE, where, "is not JSON"))
            continue
        detail_type, version = match.group(1), int(match.group(2))
        if schema.get("x-detail-type") != detail_type or schema.get("x-version") != version:
            findings.append(Finding(RULE, where, "x-detail-type and x-version do not match the file name"))
        if schema.get("type") != "object" or not isinstance(schema.get("properties"), dict) \
                or not isinstance(schema.get("required"), list) or schema.get("additionalProperties") is not False:
            findings.append(Finding(RULE, where, "must be an object schema with properties, required and additionalProperties: false"))
        elif (schema["properties"].get("schema_version") or {}).get("const") != version or "schema_version" not in schema["required"]:
            findings.append(Finding(RULE, where, f"must require schema_version with const {version}"))
        found[(detail_type, version)] = schema
    return found, findings


def check(repo: Path) -> list[Finding]:
    known, findings = contracts(repo)
    for top in SCOPE:
        for path in sorted((repo / top).rglob("*.py")) if (repo / top).is_dir() else []:
            relative = path.relative_to(repo).as_posix()
            if "__pycache__" in path.parts:
                continue
            try:
                tree = ast.parse(path.read_text())
            except (SyntaxError, UnicodeDecodeError):
                continue
            for node in ast.walk(tree):
                if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
                    continue
                if node.func.attr == "put_events" and relative != PUBLISHER:
                    findings.append(Finding(RULE, f"{relative}:{node.lineno}", f"calls put_events itself; events are published through {PUBLISHER}"))
                if node.func.attr == "publish" and isinstance(node.func.value, ast.Name) and node.func.value.id == "events":
                    literals = [a.value for a in node.args[:2] if isinstance(a, ast.Constant)]
                    literals += [k.value.value for k in node.keywords if k.arg in ("detail_type", "version") and isinstance(k.value, ast.Constant)]
                    names = [v for v in literals if isinstance(v, str)]
                    versions = [v for v in literals if isinstance(v, int) and not isinstance(v, bool)]
                    if len(names) != 1 or len(versions) != 1:
                        findings.append(Finding(RULE, f"{relative}:{node.lineno}", "publishes an event without a literal detail type and version"))
                    elif (names[0], versions[0]) not in known:
                        findings.append(Finding(RULE, f"{relative}:{node.lineno}",
                                                f"publishes {names[0]} v{versions[0]}, which has no contract in {CONTRACTS}/"))
    return findings
