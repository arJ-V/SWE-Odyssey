"""H6: one role file per function, and no wildcards in it.

Every function in services/ is deployed with the role in iam/<function>-role.json. A role file
nobody deploys, a function without one, or a policy with `*` as action or resource is a finding.
"""

import json
import re
from pathlib import Path

from gate.engine import Finding

RULE = "H6-roles"
DEPLOYED = re.compile(r"""["'](cf-[a-z0-9-]+)["']\s*[,:]\s*["']([a-z_]+)["']""")


def deployed_functions(repo: Path) -> dict[str, str]:
    """function name -> services directory, from the service_function(...) calls and tables in deploy/components."""
    found = {}
    for path in sorted((repo / "deploy" / "components").glob("*.py")):
        for name, service in DEPLOYED.findall(path.read_text()):
            if (repo / "services" / service).is_dir():
                found[name] = service
    return found


def check(repo: Path) -> list[Finding]:
    findings, functions = [], deployed_functions(repo)
    for name in sorted(functions):
        if not (repo / "iam" / f"{name}-role.json").exists():
            findings.append(Finding(RULE, f"iam/{name}-role.json", f"function {name} is deployed but has no role file"))
    for service in sorted(p.name for p in (repo / "services").iterdir() if p.is_dir() and p.name != "__pycache__"):
        if service not in functions.values():
            findings.append(Finding(RULE, f"services/{service}", "no deploy component deploys this service"))
    for path in sorted((repo / "iam").glob("*.json")):
        where = path.relative_to(repo).as_posix()
        function = path.name[:-len("-role.json")] if path.name.endswith("-role.json") else None
        if function not in functions:
            findings.append(Finding(RULE, where, "role file of a function that no deploy component deploys"))
        try:
            policy = json.loads(path.read_text())
        except ValueError:
            continue    # reported by H2-claims-roles
        statements = policy.get("Statement", [])
        for statement in statements if isinstance(statements, list) else [statements]:
            actions = statement.get("Action", [])
            resources = statement.get("Resource", [])
            for value in (actions if isinstance(actions, list) else [actions]) + (resources if isinstance(resources, list) else [resources]):
                if value == "*" or str(value).endswith(":*") and str(value).count(":") == 1:
                    findings.append(Finding(RULE, where, f"wildcard {value!r}"))
    return findings
