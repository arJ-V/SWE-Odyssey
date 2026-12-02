"""Runs the policy tests in iam/tests/*.yaml against the bundled simulator (tools only: needs PyYAML).

A test file names what it tests, either `template: <name>` (iam/templates/<name>.json.j2, rendered
for the fixture tenant `self`) or `policy: iam/<file>.json` (a platform role's policy as it is), and
lists cases. A case holds when the simulator's answer for every action on every resource equals
`expect` (allow, or deny: explicit or implicit).
"""

from __future__ import annotations

import json
from pathlib import Path

import yaml

from tenancy import policy, policy_sim


def load(repo: Path) -> list[tuple[str, dict]]:
    files = []
    for path in sorted((repo / "iam" / "tests").glob("*.yaml")):
        files.append((path.relative_to(repo).as_posix(), yaml.safe_load(path.read_text()) or {}))
    return files


def _document(repo: Path, spec: dict, tenants: dict) -> dict:
    if "template" in spec:
        return policy.render(spec["template"], policy.context(tenants["self"]))
    return json.loads((repo / spec["policy"]).read_text())


def _resources(case: dict, tenants: dict) -> list[str]:
    if "resource" in case:
        return [case["resource"]]
    return policy.kind_arns(case["kind"], tenants[case.get("owner", "self")])


def run(repo: Path) -> tuple[int, list[str]]:
    """(number of cases, failures as "file#case: what happened")."""
    count, failures = 0, []
    for name, spec in load(repo):
        tenants = {who: policy.fixture(spec[who]["tenant_id"], spec[who].get("cell", "a"))
                   for who in ("self", "other") if who in spec}
        try:
            document = _document(repo, spec, tenants)
        except Exception as exc:  # noqa: BLE001 - a broken template is a failed test file
            failures.append(f"{name}: {exc}")
            continue
        if policy_sim.has_conditions([document]):
            failures.append(f"{name}: the policy has a Condition, which the simulator cannot evaluate")
        for case in spec.get("cases", []):
            count += 1
            try:
                resources = _resources(case, tenants)
            except Exception as exc:  # noqa: BLE001
                failures.append(f"{name}#{case.get('id')}: {exc}")
                continue
            for action in case.get("actions", []):
                for resource in resources:
                    got = policy_sim.evaluate([document], action, resource)
                    if (got == policy_sim.ALLOW) != (case["expect"] == "allow"):
                        failures.append(f"{name}#{case.get('id')}: {action} on {resource} is {got}, "
                                        f"expected {case['expect']}")
    return count, failures
