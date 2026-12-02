"""H3: tenant state changes go through tenancy/state.py, and every event has a contract."""

import ast
import json
import re
from pathlib import Path

from gate import scan
from gate.engine import Finding

RULE = "H3-transitions"
STATE_HOME = "tenancy/state.py"
TABLE_USERS = ("tenancy/registry.py", STATE_HOME)
PUBLISH = re.compile(r"""events\.publish\(\s*["']([A-Za-z]+)["']""")


def _assigned(tree: ast.Module, name: str):
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == name for t in node.targets):
            return ast.literal_eval(node.value)
    return None


def check(repo: Path) -> list[Finding]:
    findings = []
    for path in scan.python_files(repo):
        name = scan.rel(repo, path)
        text = path.read_text()
        for number, line in scan.code_lines(path):
            if "TENANTS_TABLE" in line and name not in TABLE_USERS and name != "common/config.py":
                findings.append(Finding(RULE, f"{name}:{number}", "uses the tenants table outside tenancy/registry.py"))
            if name != STATE_HOME and "UpdateExpression" in line and re.search(r"#state\b|[ ,]state\s*=", line):
                findings.append(Finding(RULE, f"{name}:{number}", f"changes a tenant's state outside {STATE_HOME}"))
        if name != "common/events.py":
            for number, _ in scan.calls(path, "put_events"):
                findings.append(Finding(RULE, f"{name}:{number}", "publishes an event outside common/events.py"))
        for match in PUBLISH.finditer(text):
            if not (repo / "contracts" / "events" / f"{match.group(1)}.json").is_file():
                number = text[:match.start()].count("\n") + 1
                findings.append(Finding(RULE, f"{name}:{number}",
                                        f"publishes {match.group(1)}, which has no contract in contracts/events/"))
    tree = scan.parse(repo / STATE_HOME)
    states = _assigned(tree, "STATES") if tree else None
    moves = _assigned(tree, "TRANSITIONS") if tree else None
    if not states or not isinstance(moves, dict):
        findings.append(Finding(RULE, STATE_HOME, "STATES and TRANSITIONS are not plain literals"))
        return findings
    contract = json.loads((repo / "contracts" / "events" / "TenantStateChanged.json").read_text())
    for field in ("from", "to"):
        if sorted(contract["properties"][field].get("enum", [])) != sorted(states):
            findings.append(Finding(RULE, "contracts/events/TenantStateChanged.json",
                                    f"`{field}` does not list the states of {STATE_HOME}"))
    for origin, targets in moves.items():
        for state in (origin, *targets):
            if state not in states:
                findings.append(Finding(RULE, STATE_HOME, f"TRANSITIONS names {state!r}, which is not a state"))
    return findings
