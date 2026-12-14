"""The static rules on this repository itself: what `bin/planectl verify --static` checks on every change
(docs/runbooks/reviews.md, rule 1). H2-policy's `conftest verify` half runs only where conftest is
installed; the other rules need nothing but the repository."""

from __future__ import annotations

import shutil

import pytest

from gate import engine
from gate_testkit import ROOT, rules

STATIC = ("H1-registry", "H2-catalog", "H3-no-destroy", "H4-state-layout", "H5-migrations")


@pytest.mark.parametrize("rule", STATIC)
def test_the_repository_passes(rule):
    found = [f.line() for f in rules()[rule].check(ROOT) if f.level == "FAIL"]
    assert found == []


@pytest.mark.skipif(shutil.which("conftest") is None, reason="conftest is not installed here")
def test_the_repository_policies_pass():
    found = [f.line() for f in rules()["H2-policy"].check(ROOT) if f.level == "FAIL"]
    assert found == []


def test_every_policy_rule_has_a_test():
    from planectl import policy
    tests = "\n".join(p.read_text() for p in sorted((ROOT / "policies" / "tests").rglob("*.rego")))
    missing = [rule for ids in policy.rule_ids(ROOT).values() for rule in ids if rule not in tests]
    assert missing == []


def test_findings_print_in_the_gate_format():
    for rule in STATIC:
        for finding in rules()[rule].check(ROOT):
            assert finding.level in engine.LEVELS
            assert finding.line().startswith(f"{finding.level} {rule} ")
