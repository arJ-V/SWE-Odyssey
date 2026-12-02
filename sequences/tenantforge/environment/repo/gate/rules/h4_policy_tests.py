"""H4: tenant role policies come from templates, and the policy tests hold.

Every template in iam/templates/ has a test file in iam/tests/, every case in iam/tests/ holds
against the bundled simulator, and no platform role policy allows everything.
"""

import json
from pathlib import Path

import yaml

from gate.engine import Finding

RULE = "H4-policy-tests"


def check(repo: Path) -> list[Finding]:
    from tenancy import policy_tests

    findings = []
    tested = set()
    for path in sorted((repo / "iam" / "tests").glob("*.yaml")):
        spec = yaml.safe_load(path.read_text()) or {}
        tested.add(spec.get("template"))
        if not spec.get("cases"):
            findings.append(Finding(RULE, path.relative_to(repo).as_posix(), "test file has no cases"))
    for path in sorted((repo / "iam" / "templates").glob("*.json.j2")):
        if path.name[:-len(".json.j2")] not in tested:
            findings.append(Finding(RULE, path.relative_to(repo).as_posix(), "template has no test file in iam/tests/"))
    _, failures = policy_tests.run(repo)
    for failure in failures:
        where, _, what = failure.partition(": ")
        findings.append(Finding(RULE, where, what))
    for path in sorted((repo / "iam").glob("*.json")):
        try:
            document = json.loads(path.read_text())
        except ValueError:
            findings.append(Finding(RULE, path.relative_to(repo).as_posix(), "policy is not JSON"))
            continue
        statements = document.get("Statement", [])
        for statement in statements if isinstance(statements, list) else [statements]:
            if statement.get("Effect") == "Allow" and statement.get("Action") in ("*", ["*"]) \
                    and statement.get("Resource") in ("*", ["*"]):
                findings.append(Finding(RULE, path.relative_to(repo).as_posix(), "policy allows every action on every resource"))
    return findings
