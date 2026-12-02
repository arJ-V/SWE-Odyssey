"""OPS-iam: every function's access is a reviewed policy file.

Each function a component deploys has iam/<function>.json; every file in iam/ belongs to
something that is deployed; no statement allows every action of a service, and only actions that
have no resource-level form may use Resource "*".
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from gate.engine import Finding

RULE = "OPS-iam-policies"
DEPLOYED = re.compile(r"""deploy_service\(\s*["']([a-z0-9-]+)["']""")
UNSCOPED_OK = {"cloudwatch:PutMetricData", "cloudwatch:DescribeAlarms", "cloudwatch:ListMetrics"}


def _list(value) -> list:
    return value if isinstance(value, list) else [value]


def check(repo: Path) -> list[Finding]:
    findings = []
    components = "\n".join(p.read_text() for p in sorted((repo / "deploy" / "components").glob("*.py")))
    functions = set(DEPLOYED.findall(components))
    for function in sorted(functions):
        if not (repo / "iam" / f"{function}.json").is_file():
            findings.append(Finding(RULE, f"iam/{function}.json", f"is missing; a component deploys {function}"))
    for path in sorted((repo / "iam").glob("*.json")):
        relative = path.relative_to(repo).as_posix()
        if path.stem not in functions and f"{path.name}" not in components:
            findings.append(Finding(RULE, relative, "is not used by any component"))
        try:
            statements = _list(json.loads(path.read_text())["Statement"])
        except (ValueError, KeyError, TypeError):
            findings.append(Finding(RULE, relative, "is not a policy document"))
            continue
        for statement in statements:
            sid = statement.get("Sid", "?")
            actions, resources = _list(statement.get("Action", [])), _list(statement.get("Resource", []))
            if statement.get("Effect") != "Allow":
                continue
            for action in actions:
                if action == "*" or action.endswith(":*"):
                    findings.append(Finding(RULE, f"{relative}#{sid}", f"allows {action}"))
            if "*" in resources and not set(actions) <= UNSCOPED_OK:
                findings.append(Finding(RULE, f"{relative}#{sid}", "uses Resource \"*\" for actions that can be scoped"))
    return findings
