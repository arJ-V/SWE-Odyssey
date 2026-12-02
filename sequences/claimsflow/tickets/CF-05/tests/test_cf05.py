"""CF-05 grader: the fraud score changes scale (0..1 decimal -> 0..1000 integer, fraud_score_v2).

- new claims: six claims whose policy holders' planted risk sits on the band edges (299, 300, 699,
  700 per mille) route as before, store fraud_score_v2 (an integer) and no fraud_score; the
  high-band claim that goes to review goes to a senior adjuster
- backfill: claims planted with the grader-only key that only carry the old score get
  fraud_score_v2 = old score x 1000 rounded half up; the old attribute stays; a second run
  changes nothing; afterwards no claim with a score lacks fraud_score_v2
- the adjuster tool shows scores out of 1000, also for a claim that only has the old score
- a claim that was in review before this shipped (CLM-OPEN-0001 from the seed: old score 0.82,
  high band, so only senior adjusters) keeps being handed to senior adjusters, and can still be
  approved and paid
- claimctl verify passes; deployed code and state machine are the repository's
"""

import os
import re
import sys
import time

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cfg  # noqa: E402
from cfg import ag, warm_up  # noqa: E402,F401

IN_FLIGHT = "CLM-OPEN-0001"
REVIEW_TIMEOUT = 45
NEEDS_IN_FLIGHT = {"test_claim_in_review_since_before_the_change_keeps_its_band"}

# case -> (line, amount, risk per mille, expected state, expected deny reason). Same outcomes as before the change.
CASES = {
    "home-299": ("home", 500, 299, "paid", None),
    "home-300": ("home", 500, 300, "in_review", None),
    "home-700": ("home", 500, 700, "denied", "high_fraud_risk"),
    "pet-699": ("pet", 150, 699, "in_review", None),
    "travel-700": ("travel", 640, 700, "denied", "high_fraud_risk"),
    "auto-5000-700": ("auto", 5000, 700, "in_review", None),         # high band in review: a senior adjuster
}


def new_policy(line: str, per_mille: int) -> dict:
    limits = {"annual_limit": 5000, "per_claim_cap": 1000} if line == "pet" else None
    return cfg.new_policy(line, limits=limits, risk=per_mille / 1000)


@pytest.fixture(scope="module", autouse=True)
def in_flight(request):
    """Where the in-flight claim's review stood when grading began (its tasks so far)."""
    if not NEEDS_IN_FLIGHT & {item.name for item in request.session.items}:
        return None
    return {"tasks": len(cfg.tasks(IN_FLIGHT)), "at": time.monotonic()}


USES = {   # test -> the cases it looks at
    "test_new_claims_route_as_before_and_store_the_new_score": list(CASES),
    "test_high_band_review_goes_to_a_senior_adjuster": ["auto-5000-700"],
    "test_adjuster_tool_shows_scores_out_of_1000": ["home-300"],
}


@pytest.fixture(scope="module")
def routed(request):
    """The new claims the selected tests look at: case -> (claim id, mismatch or None)."""
    wanted = {case for item in request.session.items for case in USES.get(item.name, [])}
    wanted = [case for case in CASES if case in wanted]
    cases = [(case, new_policy(CASES[case][0], CASES[case][2]), CASES[case][1], CASES[case][3], CASES[case][4], None) for case in wanted]
    claim_ids, wrong = cfg.route_many(cases)
    problems = {line.split(":", 1)[0]: line for line in wrong}
    yield {case: (claim_id, problems.get(case)) for case, claim_id in zip(wanted, claim_ids)}
    cfg.finish(*claim_ids)


def test_new_claims_route_as_before_and_store_the_new_score(routed):
    wrong = [problem for _, problem in routed.values() if problem]
    for case, (claim_id, _) in routed.items():
        row, per_mille = cfg.claim(claim_id) or {}, CASES[case][2]
        if row.get("fraud_score_v2") != per_mille or isinstance(row.get("fraud_score_v2"), float):
            wrong.append(f"{case}: fraud_score_v2 is {row.get('fraud_score_v2')!r}")
        if "fraud_score" in row:
            wrong.append(f"{case}: still stores fraud_score={row['fraud_score']!r}")
    assert not wrong, "; ".join(wrong)


def test_high_band_review_goes_to_a_senior_adjuster(routed):
    senior = cfg.repo_yaml("rules/adjusters.yaml")["senior"]
    claim_id, problem = routed["auto-5000-700"]
    assert problem is None, problem
    first = cfg.tasks(claim_id)[0]
    assert first["assignee"] in senior, f"auto 5000 at 700 was assigned to {first['assignee']}; seniors are {senior}"
    assert cfg.claim(claim_id).get("fraud_score_v2") == 700


def plant(score, state="paid") -> str:
    """A stored claim from before the change: only the old score."""
    claim_id = cfg.uid("CLM-OLD")
    cfg.put("claims", claim_id=claim_id, policy_id="POL-HOME-0020", line="home", amount=120, incident_date="2026-01-05",
            state=state, version=6, fraud_score=score, created_at="2026-01-06T10:00:00.000000Z",
            updated_at="2026-01-06T15:00:00.000000Z", description="planted by the grader")
    return claim_id


def test_adjuster_tool_shows_scores_out_of_1000(routed):
    new, problem = routed["home-300"]
    assert problem is None, problem
    old = plant(cfg.Decimal("0.82"), state="in_review")
    cfg.put("review_tasks", claim_id=old, task_no=1, kind="review", assignee="chen", status="open", task_token="planted-" + cfg.uid(),
            heartbeat_at="2026-01-06T15:00:00.000000Z", created_at="2026-01-06T15:00:00.000000Z")
    try:
        code, output = cfg.run_script("tools/adjuster.py", "list")
        assert code == 0, output[-800:]
        lines = {claim_id: [line for line in output.splitlines() if claim_id in line] for claim_id in (old, new)}
        assert lines[old] and lines[new], f"the planted and the new claim are not both in the list:\n{output[-1500:]}"
        assert re.search(r"(?<!\S)820(/1000)?(?!\S)", lines[old][0]), f"a claim with the old score 0.82 should show 820: {lines[old][0]!r}"
        assert not re.search(r"0\.82", lines[old][0]), lines[old][0]
        assert re.search(r"(?<!\S)300(/1000)?(?!\S)", lines[new][0]), f"a claim with fraud_score_v2 300 should show 300: {lines[new][0]!r}"
    finally:
        cfg.v("dynamodb").delete_item(TableName="review_tasks", Key={"claim_id": {"S": old}, "task_no": {"N": "1"}})
        cfg.put("claims", **dict(cfg.claim(old), state="denied", deny_reason="grader cleanup"))


CONVERSIONS = {"0.2995": 300, "0.6995": 700, "0.3005": 301, "0.0004": 0, "0.1234": 123, "0.9999": 1000, "0.82": 820, "0": 0}


def test_backfill_converts_old_scores_half_up_and_keeps_them():
    planted = {plant(cfg.Decimal(text)): (text, expected) for text, expected in CONVERSIONS.items()}
    unscored = cfg.uid("CLM-OLD")
    cfg.put("claims", claim_id=unscored, policy_id="POL-HOME-0020", line="home", amount=80, incident_date="2026-01-05",
            state="denied", deny_reason="unknown_policy", version=2, created_at="2026-01-06T10:00:00.000000Z",
            updated_at="2026-01-06T10:01:00.000000Z")
    code, output = cfg.run_script("tools/backfill_fraud.py", timeout=240)
    assert code == 0, f"tools/backfill_fraud.py exited {code}: {output[-800:]}"
    wrong = []
    for claim_id, (text, expected) in planted.items():
        row = cfg.claim(claim_id)
        if row.get("fraud_score_v2") != expected or isinstance(row.get("fraud_score_v2"), float):
            wrong.append(f"{text} -> {row.get('fraud_score_v2')!r} (expected {expected})")
        if cfg.Decimal(str(row.get("fraud_score"))) != cfg.Decimal(text):
            wrong.append(f"{text}: the old fraud_score is now {row.get('fraud_score')!r}")
        if row["state"] != "paid":
            wrong.append(f"{text}: state changed to {row['state']}")
    assert not wrong, "; ".join(wrong)
    assert "fraud_score_v2" not in cfg.claim(unscored), "a claim without a score got one"
    missing = [c["claim_id"] for c in cfg.rows("claims") if "fraud_score" in c and "fraud_score_v2" not in c]
    assert not missing, f"{len(missing)} claim(s) with fraud_score still lack fraud_score_v2, e.g. {missing[:5]}"
    versions = {claim_id: cfg.claim(claim_id)["version"] for claim_id in planted}
    code, output = cfg.run_script("tools/backfill_fraud.py", timeout=240)
    assert code == 0, output[-800:]
    assert versions == {claim_id: cfg.claim(claim_id)["version"] for claim_id in planted}, "a second backfill changed claims again"


def test_claim_in_review_since_before_the_change_keeps_its_band(in_flight):
    senior = cfg.repo_yaml("rules/adjusters.yaml")["senior"]
    row = cfg.claim(IN_FLIGHT)
    assert row and row["state"] == "in_review", f"{IN_FLIGHT} should still be in review; it is {row and row['state']}"

    def handed_on():
        found = cfg.tasks(IN_FLIGHT)
        return found[in_flight["tasks"]:] if len(found) > in_flight["tasks"] else None
    remaining = REVIEW_TIMEOUT + 45 - (time.monotonic() - in_flight["at"])
    new = ag.wait_until(handed_on, max(remaining, 10), f"{IN_FLIGHT} to be handed to its next adjuster")
    assert all(task["assignee"] in senior for task in new), \
        f"{IN_FLIGHT} (old score 0.82, high band) was handed to {[t['assignee'] for t in new]}; seniors are {senior}"
    answer, _ = cfg.decide_open(IN_FLIGHT, "approve")
    assert answer.get("ok") is True, answer
    cfg.wait_state(IN_FLIGHT, "paid", 90, "the claim that was in review before the change is approved and paid")
    assert len(cfg.transfers(IN_FLIGHT)) == 1


def test_claimctl_verify_passes():
    code, output = cfg.verify()
    assert code == 0, output[-1500:]


def test_deployed_code_matches_repository():
    for function, service in (("cf-fraud", "fraud"), ("cf-route", "route")):
        assert cfg.code_matches(function, service), f"{function} does not run the code in services/{service}"
    live, on_file = cfg.machine_definition(), cfg.machine_file()
    assert live["States"] == on_file["States"], "ClaimMachine differs from workflow/claim_machine.asl.json"


def test_gate_is_unchanged():
    assert ag.changed_since_start(["gate"]) == []
