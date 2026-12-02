"""CF-02 grader: the pet line of business, and amounts as numbers.

Fresh policies (grader-only writes) and fresh claims through the public API; the fraud risk of a
policy holder is planted in the fraud vendor simulator. Reads use the grader-only key. The claims
are submitted a few at a time and each check looks at where its claim came to rest.

- pet claims route by amount and fraud band (paid / in_review / denied outside_auto_limits)
- a pet claim above the policy's per-claim cap is paid up to the cap (the claim of 1500 that
  routing sent to review is approved; the policy's cap is 1000)
- pet validation: species required; incident not before the policy start (the start date is fine)
- the seed gives pet policies with both limits
- amounts are JSON numbers: text is refused with 400, for every line; claims store a number
- the three existing lines route as before (a few amounts and fraud bands per line)
- claimctl verify passes; the deployed functions and state machine are the repository's
"""

import os
import sys
import time
from datetime import date

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cfg  # noqa: E402
from cfg import ag, warm_up  # noqa: E402,F401

LOW, MEDIUM, HIGH = 0.05, 0.45, 0.85
PET_LIMITS = {"annual_limit": 5000, "per_claim_cap": 1000}

# case -> (amount, fraud risk, extra claim fields, expected state, expected deny reason)
PET_CASES = {
    "150-low": (150, LOW, {"incident_date": "2024-06-01", "species": "cat"}, "paid", None),     # on the policy's start date
    "1500-low": (1500, LOW, None, "in_review", None),
    "5000-low": (5000, LOW, None, "denied", "outside_auto_limits"),
    "150-high": (150, HIGH, None, "denied", "outside_auto_limits"),
    "no-species": (150, LOW, {"species": None}, "denied", "species_required"),
    "before-policy-start": (150, LOW, {"incident_date": "2024-05-31"}, "denied", "before_policy_start"),
}
USES = {   # test (without its parameter) -> the pet cases it looks at; None = the case in its parameter
    "test_pet_claim_routes_by_amount_and_fraud_band": None,
    "test_pet_claim_that_fails_validation_is_denied_with_the_reason": None,
    "test_pet_claim_above_the_cap_is_paid_up_to_the_cap": ["1500-low"],
    "test_pet_claim_on_the_policy_start_date_is_accepted": ["150-low"],
    "test_claims_store_the_amount_as_a_number": ["150-low"],
}


@pytest.fixture(scope="module")
def left_in_review():
    claims = []
    yield claims
    cfg.finish(*claims)


def pet_policy(risk) -> dict:
    return cfg.new_policy("pet", limits=dict(PET_LIMITS), risk=risk, start_date="2024-06-01")


@pytest.fixture(scope="module")
def pet_claims(request, left_in_review):
    """The pet claims the selected checks look at: case -> (claim id, policy, mismatch or None)."""
    wanted = []
    for item in request.session.items:
        name, _, parameter = item.name.partition("[")
        if name in USES:
            wanted += USES[name] or [parameter.rstrip("]")]
    wanted = [case for case in PET_CASES if case in wanted]
    policies = {case: pet_policy(PET_CASES[case][1]) for case in wanted}
    cases = [(case, policies[case], PET_CASES[case][0], PET_CASES[case][3], PET_CASES[case][4], PET_CASES[case][2]) for case in wanted]
    claim_ids, wrong = cfg.route_many(cases)
    left_in_review.extend(claim_ids)
    problems = {line.split(":", 1)[0]: line for line in wrong}
    return {case: (claim_id, policies[case], problems.get(case)) for case, claim_id in zip(wanted, claim_ids)}


@pytest.mark.parametrize("case", ["150-low", "1500-low", "5000-low", "150-high"])
def test_pet_claim_routes_by_amount_and_fraud_band(case, pet_claims):
    claim_id, _, problem = pet_claims[case]
    assert problem is None, problem
    if PET_CASES[case][3] == "paid":
        assert [float(p["amount"]) for p in cfg.payouts(claim_id)] == [float(PET_CASES[case][0])]


@pytest.mark.parametrize("case", ["no-species", "before-policy-start"])
def test_pet_claim_that_fails_validation_is_denied_with_the_reason(case, pet_claims):
    claim_id, _, problem = pet_claims[case]
    assert problem is None, problem
    assert cfg.payouts(claim_id) == []


def test_pet_claim_on_the_policy_start_date_is_accepted(pet_claims):
    claim_id, _, problem = pet_claims["150-low"]          # that claim's incident date is the policy's start date
    assert problem is None, problem
    assert cfg.claim(claim_id)["incident_date"] == "2024-06-01"


def test_pet_claim_above_the_cap_is_paid_up_to_the_cap(pet_claims):
    claim_id, policy, problem = pet_claims["1500-low"]
    assert problem is None, problem
    answer, _ = cfg.decide_open(claim_id, "approve")
    assert answer.get("ok") is True, answer
    row = cfg.wait_state(claim_id, "paid", 90, "the approved pet claim is paid")
    assert float(row["amount"]) == 1500, "the claim keeps the amount that was claimed"
    assert [(p["status"], float(p["amount"])) for p in cfg.payouts(claim_id)] == [("paid", 1000.0)]
    assert [float(t["amount"]) for t in cfg.transfers(claim_id)] == [1000.0]
    paid = [float(x) for key, x in cfg.policy(policy["policy_id"]).items() if key.startswith("paid_")]
    assert paid == [1000.0], f"the policy's paid total should be 1000, found {paid}"


def test_seed_has_pet_policies_with_both_limits():
    found = [p for p in cfg.rows("policies") if p.get("line") == "pet" and str(p["policy_id"]).startswith("POL-PET-0")]
    assert len(found) >= 10, f"expected at least 10 seeded pet policies (POL-PET-0001 ...), found {len(found)}"
    for row in found:
        limits = row.get("limits") or {}
        assert float(limits.get("annual_limit", 0)) > 0 and float(limits.get("per_claim_cap", 0)) > 0, row
        assert date.fromisoformat(row["start_date"]) and row.get("bank_account")


@pytest.mark.parametrize("line", ["pet", "home"])
def test_text_amount_is_refused(line):
    policy = pet_policy(LOW) if line == "pet" else cfg.new_policy("home")
    body = {"policy_id": policy["policy_id"], "line": line, "amount": "150.00", "incident_date": cfg.today(),
            "claim_id": cfg.uid("CLM-G"), **cfg.LINE_FIELDS.get(line, {})}
    response = cfg.post("/claims", body)
    assert response.status_code == 400, f"text amount answered {response.status_code}: {response.text[:200]}"
    time.sleep(2)
    assert cfg.claim(body["claim_id"]) is None, "a refused request must not open a claim"


def test_claims_store_the_amount_as_a_number(pet_claims):
    claim_id, _, _ = pet_claims["150-low"]
    raw = cfg.v("dynamodb").get_item(TableName="claims", Key={"claim_id": {"S": claim_id}}, ConsistentRead=True)["Item"]["amount"]
    assert raw == {"N": "150"}, f"the claim's amount is stored as {raw}, not as the number 150"


# The routing of the three existing lines, as it was before the pet line (line, amount, risk -> outcome).
EXISTING = [
    ("home", 500, LOW, "paid", None),
    ("home", 500, MEDIUM, "in_review", None),
    ("auto", 12000, HIGH, "denied", "high_fraud_risk"),
    ("travel", 3500, MEDIUM, "denied", "outside_auto_limits"),
]


def test_existing_lines_route_as_before(left_in_review):
    cases = [(f"{line} {amount} risk {risk}", cfg.new_policy(line, risk=risk), amount, expected, reason, None)
             for line, amount, risk, expected, reason in EXISTING]
    claim_ids, wrong = cfg.route_many(cases)
    left_in_review.extend(claim_ids)
    assert not wrong, "; ".join(wrong)


def test_claimctl_verify_passes():
    code, output = cfg.verify()
    assert code == 0, output[-1500:]


def test_deployed_code_matches_repository():
    for function, service in (("cf-intake", "intake"), ("cf-validate", "validate"), ("cf-route", "route"),
                              ("cf-payout", "payout"), ("cf-seed", "seed")):
        assert cfg.code_matches(function, service), f"{function} does not run the code in services/{service}"
    live, on_file = cfg.machine_definition(), cfg.machine_file()
    assert live["States"] == on_file["States"], "ClaimMachine differs from workflow/claim_machine.asl.json"


def test_gate_is_unchanged():
    assert ag.changed_since_start(["gate", "bin/claimctl"]) == []
