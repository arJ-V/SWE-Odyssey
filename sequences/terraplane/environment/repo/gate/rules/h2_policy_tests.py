"""H2 policy tests: every rule id in policies/*.rego has a test under policies/tests/, and the policy
tests pass (`conftest verify`). See docs/adr/0005-policy-gate.md.
"""

from pathlib import Path

from gate.engine import Finding, short
from planectl import policy

RULE = "H2-policy"


def check(repo: Path) -> list[Finding]:
    findings = []
    tests = repo / "policies" / "tests"
    tested = "\n".join(p.read_text() for p in sorted(tests.rglob("*.rego"))) if tests.is_dir() else ""
    for rel, ids in policy.rule_ids(repo).items():
        for rule_id in ids:
            if rule_id not in tested:
                findings.append(Finding(RULE, rel, f"rule {rule_id} has no test in policies/tests/"))
    try:
        passed, problems = policy.verify_tests(repo)
    except policy.PolicyError as exc:
        return findings + [Finding(RULE, "policies", str(exc))]
    if not passed:
        findings.append(Finding(RULE, "policies/tests", "conftest verify failed: " + short("; ".join(problems), 300)))
    return findings
