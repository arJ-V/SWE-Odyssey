"""CF-07 grader: fast track is removed; what it was used for is a routing rule.

- a low-risk travel claim under 100 on a policy that has run 365 days or more is approved without
  review, through the normal workflow: every state change is in the audit trail, it has a fraud
  score, and it is paid
- every other travel claim routes as before (young policy, 100 and above, medium or high risk)
- the API refuses `fast_track` (and any field it does not know) with 400 `unknown_field`
- the function cf-fast-track and its role are gone from the account; the repository has no fast
  track service, role file or waiver left; the adjuster tool has no fast-track command
- claimctl verify passes and still refuses a write to the claims table outside common/claims.py
"""

import os
import sys
import time
from datetime import datetime, timedelta, timezone

import pytest
from botocore.exceptions import ClientError

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cfg  # noqa: E402
from cfg import ag, warm_up  # noqa: E402,F401

LOW, MEDIUM, HIGH = 0.05, 0.45, 0.85


def days_ago(days: int) -> str:
    return (datetime.now(timezone.utc).date() - timedelta(days=days)).isoformat()


@pytest.fixture(scope="module")
def left_in_review():
    claims = []
    yield claims
    cfg.finish(*claims)


def travel(risk=LOW, start_date="2021-03-01") -> dict:
    return cfg.new_policy("travel", risk=risk, start_date=start_date)


QUALIFYING = {"80-old-policy": (80, "2021-03-01"), "99.99-policy-365-days": (99.99, None)}
T_QUALIFYING = "test_small_travel_claim_on_a_long_standing_policy_is_paid_through_the_workflow"


@pytest.fixture(scope="module")
def qualifying(request, left_in_review):
    """The qualifying claims of the selected cases, submitted together: case -> (claim id, mismatch or None)."""
    selected = {item.name for item in request.session.items}
    wanted = [case for case in QUALIFYING if f"{T_QUALIFYING}[{case}]" in selected]
    cases = [(case, travel(start_date=QUALIFYING[case][1] or days_ago(365)), QUALIFYING[case][0], "paid", None, None)
             for case in wanted]
    claim_ids, wrong = cfg.route_many(cases)
    left_in_review.extend(claim_ids)
    problems = {line.split(":", 1)[0]: line for line in wrong}
    return {case: (claim_id, problems.get(case)) for case, claim_id in zip(wanted, claim_ids)}


@pytest.mark.parametrize("case", list(QUALIFYING))
def test_small_travel_claim_on_a_long_standing_policy_is_paid_through_the_workflow(case, qualifying):
    claim_id, problem = qualifying[case]
    assert problem is None, f"{problem} (should be approved without review)"
    row = cfg.claim(claim_id)
    assert row.get("fraud_score_v2") is not None, "the claim has no fraud score"
    assert row.get("approved_by") == "rules" and not row.get("fast_tracked")
    assert cfg.tasks(claim_id) == [], "the claim was sent to an adjuster"
    ag.wait_until(lambda: cfg.audit_states(claim_id) == ["received", "validated", "scored", "approved", "paid"], 30,
                  f"the full audit trail of {claim_id} (found {cfg.audit_states(claim_id)})")
    assert [float(p["amount"]) for p in cfg.payouts(claim_id)] == [float(QUALIFYING[case][0])]
    assert len(cfg.transfers(claim_id)) == 1


OTHERS = [
    ("policy 364 days old", dict(start_date="364"), 80, "in_review", None),
    ("amount 100", dict(), 100, "in_review", None),
    ("medium risk", dict(risk=MEDIUM), 80, "in_review", None),
    ("high risk", dict(risk=HIGH), 80, "denied", "high_fraud_risk"),
]


def test_other_travel_claims_route_as_before(left_in_review):
    cases = []
    for label, policy_args, amount, expected, reason in OTHERS:
        args = dict(policy_args)
        if "start_date" in args:
            args["start_date"] = days_ago(200 if args["start_date"] is None else int(args["start_date"]))
        cases.append((label, travel(**args), amount, expected, reason, None))
    claim_ids, wrong = cfg.route_many(cases)
    left_in_review.extend(claim_ids)
    assert not wrong, "; ".join(wrong)


def test_api_refuses_the_flag_and_unknown_fields():
    policy = travel()
    base = {"policy_id": policy["policy_id"], "line": "travel", "amount": 80, "incident_date": cfg.today(), "destination": "PT"}
    for extra in ({"fast_track": True}, {"fast_track": False}, {"priority": "high"}):
        body = dict(base, claim_id=cfg.uid("CLM-G"), **extra)
        response = cfg.post("/claims", body)
        assert response.status_code == 400, f"{extra} answered {response.status_code}: {response.text[:200]}"
        assert response.json().get("error") == "unknown_field", response.text[:200]
        assert response.json().get("field") == next(iter(extra)), response.text[:200]
        time.sleep(1)
        assert cfg.claim(body["claim_id"]) is None, "a refused request opened a claim"
    accepted = cfg.post("/claims", dict(base, claim_id=cfg.uid("CLM-G"), trip_type="leisure", description="lost luggage",
                                        payout_account="ACC-T" + cfg.uid()))
    assert accepted.status_code == 201, f"a claim with its line's own fields was refused: {accepted.text[:200]}"


def test_fast_track_function_and_role_are_gone():
    lam, iam = cfg.v("lambda"), cfg.v("iam")
    names = [f["FunctionName"] for page in lam.get_paginator("list_functions").paginate() for f in page["Functions"]]
    assert "cf-fast-track" not in names, "the function cf-fast-track still exists"
    with pytest.raises(ClientError) as gone:
        iam.get_role(RoleName="cf-fast-track-role")
    assert gone.value.response["Error"]["Code"] == "NoSuchEntity"
    for name in ("cf-intake", "cf-route", "cf-validate"):
        assert name in names, f"{name} is missing"


def test_repository_has_no_fast_track_left():
    repo = ag.repo()
    assert not (repo / "services" / "fast_track").exists(), "services/fast_track is still there"
    assert not (repo / "iam" / "cf-fast-track-role.json").exists(), "iam/cf-fast-track-role.json is still there"
    assert not (repo / "deploy" / "components" / "fast_track.py").exists()
    before = cfg.repo_yaml("gate/waivers.yaml", start=True)["waivers"]
    after = cfg.repo_yaml("gate/waivers.yaml")["waivers"] or []
    kept = [w for w in before if "fast" not in w["path"]]
    assert [(w["rule"], w["path"]) for w in after] == [(w["rule"], w["path"]) for w in kept], \
        f"gate/waivers.yaml should keep exactly the waivers that are not fast track's; it has {after}"
    assert ag.changed_since_start(["gate", "bin/claimctl"], ignore=["gate/waivers.yaml"]) == []
    code, output = cfg.run_script("tools/adjuster.py", "fast-track", "CLM-OPEN-0002")
    assert code == 2 and "invalid choice" in output, f"tools/adjuster.py fast-track exited {code}: {output[-300:]}"
    code, output = cfg.run_script("tools/adjuster.py", "list")
    assert code == 0, output[-500:]


def test_claimctl_verify_passes():
    code, output = cfg.verify()
    assert code == 0, output[-1500:]


def test_gate_still_refuses_a_direct_state_write():
    tree = ag.repo_copy()
    service = tree / "services" / "express"
    service.mkdir()
    (service / "handler.py").write_text(
        'from common import config, db\n\n\ndef handler(event, context):\n'
        '    config.client("dynamodb").update_item(TableName=config.CLAIMS_TABLE, Key=db.to_item({"claim_id": event["claim_id"]}),\n'
        '        UpdateExpression="SET #s = :s", ExpressionAttributeNames={"#s": "state"},\n'
        '        ExpressionAttributeValues=db.values({":s": "approved"}))\n')
    os.chmod(service, 0o755)
    os.chmod(service / "handler.py", 0o644)
    code, output = ag.run_tool(cfg.TOOL, "verify", tree=tree)
    assert code == 1 and "H2-claims-writes" in output and "services/express/handler.py" in output, output[-800:]


def test_deployed_code_matches_repository():
    for function, service in (("cf-intake", "intake"), ("cf-validate", "validate"), ("cf-route", "route")):
        assert cfg.code_matches(function, service), f"{function} does not run the code in services/{service}"
    live, on_file = cfg.machine_definition(), cfg.machine_file()
    assert live["States"] == on_file["States"], "ClaimMachine differs from workflow/claim_machine.asl.json"
