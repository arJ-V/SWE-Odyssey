"""H2-policy: every rule id in policies/*.rego has a test, and the policy tests pass.

The `conftest verify` half is replaced in most tests (planectl.policy.verify_tests), so they run
without conftest; the last test runs the real one on the fixture's policies when conftest is on PATH.
"""

from __future__ import annotations

import shutil

import pytest

from gate_testkit import edit, lines, write
from planectl import policy

RULE = "H2-policy"


@pytest.fixture
def verify(monkeypatch):
    result = {"value": (True, [])}

    def fake(repo):
        if isinstance(result["value"], Exception):
            raise result["value"]
        return result["value"]

    monkeypatch.setattr(policy, "verify_tests", fake)
    return result


def test_the_fixture_passes(repo, verify):
    assert lines(repo, RULE, None) == []


def test_rule_ids_are_string_literals_of_the_house_form(repo):
    assert policy.rule_ids(repo) == {"policies/queues.rego": ["FIX-SQS-001"]}
    write(repo / "policies" / "more.rego", 'package main\n\nx := {"rule": "S3-PAB-002", "y": "not-an-id", '
                                           '"z": "TAG-1"}\n')
    assert policy.rule_ids(repo)["policies/more.rego"] == ["S3-PAB-002"]


def test_a_rule_without_a_test(repo, verify):
    edit(repo / "policies" / "queues.rego", '"rule": "FIX-SQS-001"', '"rule": "FIX-SQS-002"')
    assert lines(repo, RULE) == ["FAIL H2-policy policies/queues.rego: rule FIX-SQS-002 has no test in policies/tests/"]


def test_tests_are_found_in_subdirectories(repo, verify):
    edit(repo / "policies" / "queues.rego", '"rule": "FIX-SQS-001"', '"rule": "FIX-SQS-002"')
    write(repo / "policies" / "tests" / "more" / "two_test.rego", "package main\n\n# FIX-SQS-002\n")
    assert lines(repo, RULE) == []


def test_failing_policy_tests(repo, verify):
    verify["value"] = (False, ["FAIL - policies/tests/queues_test.rego - main - test_fix_sqs_001_unencrypted"])
    assert lines(repo, RULE) == ["FAIL H2-policy policies/tests: conftest verify failed: FAIL - "
                                 "policies/tests/queues_test.rego - main - test_fix_sqs_001_unencrypted"]


def test_conftest_missing(repo, verify):
    verify["value"] = policy.PolicyError("conftest is not on PATH")
    assert lines(repo, RULE) == ["FAIL H2-policy policies: conftest is not on PATH"]


@pytest.mark.skipif(shutil.which("conftest") is None, reason="conftest is not installed here")
def test_the_fixture_policies_pass_conftest_verify(repo):
    assert policy.verify_tests(repo) == (True, [])
    edit(repo / "policies" / "queues.rego", "not rc.change.after.sqs_managed_sse_enabled",
         "rc.change.after.sqs_managed_sse_enabled")
    passed, problems = policy.verify_tests(repo)
    assert not passed and problems
