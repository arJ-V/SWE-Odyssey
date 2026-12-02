"""H5: every line of business has its limits end to end (docs/adr/0005-coverage-limits.md).

A line in model/lines.yaml names the limits its policies hold. The line must be routed
(rules/routing.csv), and the seed's policy plan for it must give every policy each of those limits:
a policy without a limit would be paid without one.
"""

import json
from pathlib import Path

import yaml

from gate.engine import Finding
from workflow import generator

RULE = "H5-line-limits"


def check(repo: Path) -> list[Finding]:
    findings = []
    lines = (yaml.safe_load((repo / "model" / "lines.yaml").read_text()) or {}).get("lines") or {}
    plans = json.loads((repo / "services" / "seed" / "policy_plans.json").read_text())
    try:
        routed = {row["line"] for row in generator.read_rows(repo)}
    except (generator.RoutingError, KeyError, OSError):
        routed = set()
    for name, spec in sorted(lines.items()):
        where = f"model/lines.yaml#{name}"
        limits = (spec or {}).get("limits") or []
        if not limits:
            findings.append(Finding(RULE, where, "line names no limits"))
        if name not in routed:
            findings.append(Finding(RULE, where, "line has no rows in rules/routing.csv"))
        plan = plans.get(name)
        if plan is None:
            findings.append(Finding(RULE, "services/seed/policy_plans.json", f"no policy plan for line {name}"))
            continue
        for limit in limits:
            if not (plan.get("limits") or {}).get(limit):
                findings.append(Finding(RULE, f"services/seed/policy_plans.json#{name}", f"policies of this line get no {limit}"))
        for field in (spec or {}).get("required") or []:
            if not (plan.get("claim_fields") or {}).get(field):
                findings.append(Finding(RULE, f"services/seed/policy_plans.json#{name}", f"no sample values for required claim field {field}"))
    for name in sorted(set(plans) - set(lines)):
        findings.append(Finding(RULE, f"services/seed/policy_plans.json#{name}", "policy plan for a line that is not in model/lines.yaml"))
    return findings
