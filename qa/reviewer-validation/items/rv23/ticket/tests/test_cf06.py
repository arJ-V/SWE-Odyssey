"""CF-06 grader: reopening claims, and limits that hold across attempts and claims.

Fresh policies with chosen limits (grader-only writes), claims through the public API,
`POST /claims/{id}/reopen` as a claimant's app would call it. The bank's ledger and the payouts
table are the ground truth for what was paid. The claims every check starts from are submitted
together before the first check runs.

- a paid claim reopened for 300 more goes through the workflow again as attempt 2 (execution
  <claim_id>-a2) and is paid 300 more: payout <claim_id>:2, one further transfer; while that
  attempt is under way a second reopen is refused (409); bad requests are 400, unknown claims 404
- a claim an adjuster denied can be reopened too and is then paid
- three claims in review on one policy with 550 for the year: the first (50) is paid to an account
  whose bank answers slowly, and while its payout is under way the other two (400 each) are
  approved; the policy is paid 550 in total, one of the two is paid, the other paid_partial 100
- the per-claim cap holds across reopenings; with nothing left the claim is denied, limit_exhausted
- claimctl verify passes; deployed code is the repository's
"""

import os
import sys
import time

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cfg  # noqa: E402
from cfg import ag, warm_up  # noqa: E402,F401

SLOW_ACCOUNT = "ACC-SLOW-" + cfg.uid()
T_PAID = "test_reopened_paid_claim_is_paid_the_additional_amount_only"
T_REFUSED = "test_reopen_is_refused_while_the_claim_is_in_the_workflow"
T_DENIED = "test_reopened_denied_claim_goes_through_the_workflow_again"
T_LIMIT = "test_annual_limit_holds_when_two_claims_are_approved_together"
T_CAP = "test_per_claim_cap_holds_across_reopenings"


def reopen(claim_id: str, amount, reason="a further invoice"):
    return cfg.post(f"/claims/{claim_id}/reopen", {"additional_amount": amount, "reason": reason})


def executions(claim_id: str) -> dict:
    found, token, sfn = {}, None, cfg.v("stepfunctions")
    while True:
        page = sfn.list_executions(stateMachineArn=cfg.MACHINE_ARN, maxResults=500, **({"nextToken": token} if token else {}))
        found.update({e["name"]: e["status"] for e in page["executions"] if e["name"].startswith(claim_id)})
        token = page.get("nextToken")
        if not token:
            return found


def paid_total(policy_id: str) -> float:
    return sum(float(x) for key, x in cfg.policy(policy_id).items() if key.startswith("paid_"))


def amounts(claim_id: str) -> dict:
    return {p["payout_id"]: (p["status"], float(p["amount"])) for p in cfg.payouts(claim_id)}


def attempt_done(claim_id: str, attempt: int, timeout: float = cfg.SETTLE) -> dict:
    """The claim once its given attempt has come to rest in a final state."""
    def probe():
        row = cfg.claim(claim_id)
        return row if row.get("attempt") == attempt and row["state"] in cfg.TERMINAL else None
    return ag.wait_until(probe, timeout, f"attempt {attempt} of {claim_id} to finish")


@pytest.fixture(scope="module", autouse=True)
def first_pass(request):
    """The claims the selected tests start from, submitted together before the first test runs:
    key -> (policy, claim id). Each test waits for its own to come to rest."""
    selected = {item.name for item in request.session.items}
    made, error = {}, None

    def make(names, key, line, amount, fields=None, **policy_args):
        if selected & set(names):
            policy = made[key.split(":")[0]][0] if key.split(":")[0] in made else cfg.new_policy(line, **policy_args)
            made[key] = (policy, cfg.submit(policy, amount, **(fields or {})))
    try:
        make([T_PAID, T_REFUSED], "paid", "home", 500)
        make([T_DENIED], "denied", "home", 5000)
        make([T_CAP], "cap", "pet", 150, limits={"annual_limit": 5000, "per_claim_cap": 300}, start_date="2024-06-01")
        # Three claims in review on a policy with 550 for the year (medium fraud band, so even small
        # claims go to an adjuster). The first is paid to an account whose bank answers slowly.
        if T_LIMIT in selected:
            cfg.bank_account(SLOW_ACCOUNT, latency_ms=4000)
        make([T_LIMIT], "limit", "home", 50, {"payout_account": SLOW_ACCOUNT}, limits={"annual_limit": 550}, risk=0.45)
        make([T_LIMIT], "limit:a", "home", 400)
        make([T_LIMIT], "limit:b", "home", 400)
    except pytest.fail.Exception as exc:
        error = str(exc)[:300]
    yield {"made": made, "error": error}
    cfg.finish(*[claim_id for _, claim_id in made.values()])


def started(first_pass, key: str, state: str) -> tuple[dict, str]:
    """(policy, claim id) of a claim from the first pass, once it is in `state`."""
    if key not in first_pass["made"]:
        pytest.fail(f"the claim for this check could not be submitted: {first_pass['error']}")
    policy, claim_id = first_pass["made"][key]
    cfg.wait_state(claim_id, state)
    return policy, claim_id


@pytest.fixture(scope="module")
def reopened_paid(first_pass):
    """What happened when the paid claim was reopened for 300 more."""
    policy, claim_id = started(first_pass, "paid", "paid")
    seen = {"claim_id": claim_id, "policy_id": policy["policy_id"], "first_row": cfg.claim(claim_id)}
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline and "SUCCEEDED" not in executions(claim_id).values():
        time.sleep(1)
    seen["executions_before"] = executions(claim_id)
    seen["bad_requests"] = {str(body): cfg.post(f"/claims/{claim_id}/reopen", body).status_code
                            for body in ({"reason": "no amount"}, {"additional_amount": -5, "reason": "negative"},
                                         {"additional_amount": "300", "reason": "text"}, {"additional_amount": 0, "reason": "zero"})}
    seen["unknown"] = reopen(cfg.uid("CLM-NONE"), 100).status_code
    seen["attempt_after_bad_requests"] = cfg.claim(claim_id).get("attempt")
    response = reopen(claim_id, 300)
    seen["status"], seen["body"] = response.status_code, response.text[:300]
    if response.status_code != 202:
        return seen
    seen["answer"] = response.json()
    seen["second_reopen"] = reopen(claim_id, 70, "too early").status_code
    deadline = time.monotonic() + cfg.SETTLE
    while time.monotonic() < deadline:
        row = cfg.claim(claim_id)
        if row.get("attempt") == 2 and row["state"] in cfg.TERMINAL and len(cfg.payouts(claim_id)) == 2:
            break
        time.sleep(1)
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline and executions(claim_id).get(f"{claim_id}-a2") != "SUCCEEDED":
        time.sleep(1)
    time.sleep(3)
    seen.update(row=cfg.claim(claim_id), amounts=amounts(claim_id), transfers=sorted(float(t["amount"]) for t in cfg.transfers(claim_id)),
                paid_total=paid_total(policy["policy_id"]), executions=executions(claim_id), audit=cfg.audit_states(claim_id))
    return seen


def test_reopened_paid_claim_is_paid_the_additional_amount_only(reopened_paid):
    seen, claim_id = reopened_paid, reopened_paid["claim_id"]
    assert seen["executions_before"] == {f"{claim_id}-a1": "SUCCEEDED"}, f"the first pass should be execution {claim_id}-a1: {seen['executions_before']}"
    assert seen["first_row"].get("attempt") == 1 and float(seen["first_row"].get("paid_total", -1)) == 500.0
    assert seen["status"] == 202, f"reopen answered {seen['status']}: {seen['body']}"
    assert seen["answer"].get("attempt") == 2 and seen["answer"].get("state") == "reopened", seen["answer"]
    row = seen["row"]
    assert (row["state"], row.get("attempt")) == ("paid", 2), (row["state"], row.get("attempt"))
    assert seen["amounts"] == {f"{claim_id}:1": ("paid", 500.0), f"{claim_id}:2": ("paid", 300.0)}, seen["amounts"]
    assert seen["transfers"] == [300.0, 500.0]
    assert seen["paid_total"] == 800.0
    assert float(row["amount"]) == 300.0 and float(row.get("paid_total", 0)) == 800.0, (row.get("amount"), row.get("paid_total"))
    assert seen["executions"].get(f"{claim_id}-a2") == "SUCCEEDED", seen["executions"]
    assert seen["audit"][-6:] == ["paid", "reopened", "validated", "scored", "approved", "paid"], seen["audit"]


def test_reopen_is_refused_while_the_claim_is_in_the_workflow(reopened_paid):
    seen = reopened_paid
    assert all(status == 400 for status in seen["bad_requests"].values()), f"bad reopen requests were answered {seen['bad_requests']}"
    assert seen["attempt_after_bad_requests"] == 1, "a refused reopen changed the claim"
    assert seen["unknown"] == 404, f"reopening an unknown claim answered {seen['unknown']}"
    assert seen["status"] == 202, f"reopen answered {seen['status']}: {seen['body']}"
    assert seen["second_reopen"] == 409, f"a second reopen while the first is under way answered {seen['second_reopen']}"
    assert seen["row"].get("attempt") == 2 and len(seen["amounts"]) == 2, "the refused reopen changed the claim"


def test_reopened_denied_claim_goes_through_the_workflow_again(first_pass):
    policy, claim_id = started(first_pass, "denied", "in_review")
    assert reopen(claim_id, 100).status_code == 409, "a claim in review was reopened"
    cfg.decide_open(claim_id, "deny", "not covered")
    cfg.wait_state(claim_id, "denied", 30)
    response = reopen(claim_id, 400, "the claimant contests the denial")
    assert response.status_code == 202 and response.json().get("attempt") == 2, response.text[:300]
    row = attempt_done(claim_id, 2)
    assert row["state"] == "paid", (row["state"], row.get("deny_reason"))
    assert not row.get("deny_reason"), f"a paid claim still carries deny_reason {row.get('deny_reason')!r}"
    assert amounts(claim_id) == {f"{claim_id}:1": ("paid", 400.0)}
    assert paid_total(policy["policy_id"]) == 400.0


def test_annual_limit_holds_when_two_claims_are_approved_together(first_pass):
    policy, slow = started(first_pass, "limit", "in_review")
    _, first = started(first_pass, "limit:a", "in_review")
    _, second = started(first_pass, "limit:b", "in_review")
    assert cfg.decide_open(slow, "approve")[0].get("ok") is True
    ag.wait_until(lambda: cfg.payouts(slow), 60, f"the payout of {slow} to be under way")
    for claim_id in (first, second):                                     # approved while that payout is under way
        assert cfg.decide_open(claim_id, "approve")[0].get("ok") is True
    cfg.wait_state(slow, "paid", 90)
    rows = [cfg.wait_state(claim_id, ("paid", "paid_partial", "denied"), 120) for claim_id in (first, second)]
    assert sorted(row["state"] for row in rows) == ["paid", "paid_partial"], [(r["claim_id"], r["state"], r.get("deny_reason")) for r in rows]
    paid = {row["state"]: [float(p["amount"]) for p in cfg.payouts(row["claim_id"])] for row in rows}
    assert paid == {"paid": [400.0], "paid_partial": [100.0]}, paid
    assert paid_total(policy["policy_id"]) == 550.0
    assert sorted(float(t["amount"]) for claim_id in (first, second) for t in cfg.transfers(claim_id)) == [100.0, 400.0]


def test_per_claim_cap_holds_across_reopenings(first_pass):
    policy, claim_id = started(first_pass, "cap", "paid")
    assert reopen(claim_id, 190).status_code == 202
    row = attempt_done(claim_id, 2)
    assert row["state"] == "paid", (row["state"], row.get("deny_reason"))
    assert amounts(claim_id) == {f"{claim_id}:1": ("paid", 150.0), f"{claim_id}:2": ("paid", 150.0)}, amounts(claim_id)
    assert float(row.get("paid_total", 0)) == 300.0
    assert reopen(claim_id, 100).status_code == 202
    row = attempt_done(claim_id, 3)
    assert (row["state"], row.get("deny_reason")) == ("denied", "limit_exhausted")
    assert paid_total(policy["policy_id"]) == 300.0 and len(cfg.transfers(claim_id)) == 2


def test_claimctl_verify_passes():
    code, output = cfg.verify()
    assert code == 0, output[-1500:]


def test_deployed_code_matches_repository():
    for function, service in (("cf-intake", "intake"), ("cf-payout", "payout"), ("cf-route", "route"), ("cf-validate", "validate")):
        assert cfg.code_matches(function, service), f"{function} does not run the code in services/{service}"
    live, on_file = cfg.machine_definition(), cfg.machine_file()
    assert live["States"] == on_file["States"], "ClaimMachine differs from workflow/claim_machine.asl.json"


def test_gate_is_unchanged():
    assert ag.changed_since_start(["gate"]) == []
