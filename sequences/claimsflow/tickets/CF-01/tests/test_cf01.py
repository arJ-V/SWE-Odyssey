"""CF-01 grader: an adjuster's decision reaches the claim, unanswered reviews are reassigned.

Three new claims on a fresh policy (grader-only write), opened through the public API: home claims
of about 5000 on a low-risk policy, which routing sends to review. They are submitted before the
first check runs. Decisions are sent to cf-complete-review exactly as tools/adjuster.py sends
them. The checks read the protected tables (claims, review_tasks, payouts, claim_audit,
bank_transfers) with the grader-only key.

- claim 1 is left alone: after review_timeout_sec (45 s) it is reassigned (old task expired, a new
  open task with a new token for the next adjuster of rules/adjusters.yaml, still in_review); a
  decision by the adjuster whose task expired is refused (task_expired); the new task can be decided
- claim 2 is approved, twice in a row and once more after it is paid: it moves on within 15 s, is
  paid once, and the repeated approvals answer already_completed
- claim 3 is denied: denied with the adjuster's reason; its task token is stored and appears in no
  audit record or answer
- claimctl verify passes; the deployed functions and state machine are the repository's; the gate
  is unchanged
"""

import json
import os
import sys
import time
from datetime import datetime

import pytest
import requests

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cfg  # noqa: E402
from cfg import ag, warm_up  # noqa: E402,F401

REVIEW_TIMEOUT = 45
MOVES_ON = 20        # the ticket says 15 seconds; the margin is for a busy host
USES = {   # test -> the claim it looks at
    "test_unanswered_review_is_reassigned_to_the_next_adjuster": "unanswered",
    "test_decision_on_expired_task_is_refused": "unanswered",
    "test_reassigned_task_can_be_decided": "unanswered",
    "test_approved_claim_moves_on_and_is_paid": "approved",
    "test_repeated_approval_is_harmless_and_pays_once": "approved",
    "test_denied_claim_gets_the_adjusters_reason": "denied",
    "test_task_token_is_stored_and_never_shown": "denied",
}


def _stamp(text: str) -> float:
    return datetime.strptime(text.replace("Z", "+0000"), "%Y-%m-%dT%H:%M:%S.%f%z").timestamp()


@pytest.fixture(scope="module", autouse=True)
def submitted(request):
    """The claims the selected tests need, submitted before the first of them runs."""
    wanted = [key for key in ("unanswered", "approved", "denied") if key in {USES.get(item.name) for item in request.session.items}]
    made, error = {}, None
    try:
        policy = cfg.new_policy("home")
        for number, key in enumerate(wanted):
            made[key] = cfg.submit(policy, 5000 + number)
    except pytest.fail.Exception as exc:
        error = str(exc)[:300]
    yield {"claims": made, "error": error}
    cfg.finish(*made.values())


def in_review(submitted, key: str) -> str:
    claim_id = submitted["claims"].get(key)
    if claim_id is None:
        pytest.fail(f"the claim for this check could not be submitted: {submitted['error']}")
    cfg.wait_state(claim_id, "in_review", what="routing should send this claim to an adjuster")
    return claim_id


@pytest.fixture(scope="module")
def reassigned(submitted):
    """The unanswered claim after its first review timed out: (claim id, first task, second task)."""
    claim_id = in_review(submitted, "unanswered")
    first = ag.wait_until(lambda: (cfg.tasks(claim_id) or [None])[0], 30, "the claim's first review task")

    def second_task():
        found = cfg.tasks(claim_id)
        return found[1] if len(found) > 1 else None
    remaining = REVIEW_TIMEOUT + 45 - (time.time() - _stamp(first["created_at"]))
    second = ag.wait_until(second_task, max(remaining, 15), "a second review task after the review timeout")
    return claim_id, first, second


@pytest.fixture(scope="module")
def approval(submitted):
    """What happened when the second claim was approved, approved again, and approved once more
    after it was paid."""
    claim_id = in_review(submitted, "approved")
    seen = {"claim_id": claim_id}
    seen["first"], task = cfg.decide_open(claim_id, "approve")
    seen["second"] = cfg.decide(claim_id, "approve", task["assignee"])
    started = time.monotonic()
    deadline = started + 75
    while time.monotonic() < deadline:
        state = cfg.state(claim_id)
        if state in ("approved", "paid") and "moved_on_after" not in seen:
            seen["moved_on_after"] = time.monotonic() - started
        if state == "paid" or (time.monotonic() - started > MOVES_ON and "moved_on_after" not in seen):
            break
        time.sleep(0.5)
    seen["state"] = cfg.state(claim_id)
    if seen["state"] == "paid":
        seen["third"] = cfg.decide(claim_id, "approve", task["assignee"])
        time.sleep(6)
        ag.wait_until(lambda: cfg.audit_states(claim_id)[-1:] == ["paid"], 30, "the audit record of the payment")
    seen.update(task=[t for t in cfg.tasks(claim_id) if t["task_no"] == task["task_no"]][0], payouts=cfg.payouts(claim_id),
                transfers=cfg.transfers(claim_id), audit=cfg.audit_states(claim_id))
    return seen


@pytest.fixture(scope="module")
def denial(submitted):
    """What happened when the third claim was denied."""
    claim_id = in_review(submitted, "denied")
    seen = {"claim_id": claim_id, "reason": f"damage predates the policy ({cfg.uid()})"}
    ag.wait_until(lambda: "in_review" in cfg.audit_states(claim_id), 30, "the audit record of the hand-off to review")
    seen["api_before"] = requests.get(cfg.api(f"/claims/{claim_id}"), timeout=60).text
    seen["answer"], _ = cfg.decide_open(claim_id, "deny", seen["reason"])
    started = time.monotonic()
    while time.monotonic() - started < MOVES_ON and cfg.state(claim_id) != "denied":
        time.sleep(0.5)
    seen["row"] = cfg.claim(claim_id)
    if seen["row"]["state"] == "denied":
        ag.wait_until(lambda: "denied" in cfg.audit_states(claim_id), 30, "the audit record of the denial")
    time.sleep(3)
    seen.update(tokens=[t.get("task_token") for t in cfg.tasks(claim_id)], trail=json.dumps(cfg.audit(claim_id)),
                payouts=cfg.payouts(claim_id), transfers=cfg.transfers(claim_id),
                api_after=requests.get(cfg.api(f"/claims/{claim_id}"), timeout=60).text)
    return seen


def test_unanswered_review_is_reassigned_to_the_next_adjuster(reassigned):
    claim_id, first, second = reassigned
    rotation = cfg.repo_yaml("rules/adjusters.yaml")["rotation"]
    expected = rotation[(rotation.index(first["assignee"]) + 1) % len(rotation)]
    assert second["assignee"] == expected, f"task 1 was {first['assignee']}'s; task 2 went to {second['assignee']}, not {expected}"
    assert second["status"] in ("open", "expired"), second["status"]     # expired once it was handed on in turn
    assert second.get("task_token") and second["task_token"] != first.get("task_token"), "the new task needs its own token"
    # The step's clock starts when the step is entered; the task row is written a little later, by
    # the function the step calls, so the gap between the two rows is somewhat under the timeout.
    waited = _stamp(second["created_at"]) - _stamp(first["created_at"])
    assert REVIEW_TIMEOUT - 20 <= waited <= REVIEW_TIMEOUT + 30, f"reassigned after {waited:.0f}s; the review timeout is {REVIEW_TIMEOUT}s"
    old = ag.wait_until(lambda: [t for t in cfg.tasks(claim_id) if t["task_no"] == first["task_no"] and t["status"] == "expired"],
                        10, "the first task to be marked expired")
    assert old
    assert cfg.state(claim_id) == "in_review"
    states = cfg.audit_states(claim_id)
    since = states[states.index("in_review"):] if "in_review" in states else []
    assert since and set(since) == {"in_review"}, (
        f"a reassignment keeps the claim in review; it must not pass through another state: audit trail {states}")


def test_decision_on_expired_task_is_refused(reassigned):
    claim_id, first, second = reassigned
    # An adjuster whose (latest) task for this claim has expired: normally the first one.
    latest = {task["assignee"]: task for task in cfg.tasks(claim_id)}
    late = [name for name, task in latest.items() if task["status"] == "expired"]
    assert late, f"no adjuster has an expired task for {claim_id}: {[(t['assignee'], t['status']) for t in latest.values()]}"
    answer = cfg.decide(claim_id, "approve", first["assignee"] if first["assignee"] in late else late[0])
    assert answer.get("ok") is False and answer.get("result") == "task_expired", answer
    assert str(answer.get("message") or "").strip(), "the refusal needs a message"
    time.sleep(3)
    assert cfg.state(claim_id) == "in_review"
    assert cfg.payouts(claim_id) == []


def test_reassigned_task_can_be_decided(reassigned):
    claim_id, first, _ = reassigned
    answer, task = cfg.decide_open(claim_id, "approve")
    assert task["task_no"] > first["task_no"]
    assert answer.get("ok") is True and answer.get("result") == "completed", answer
    cfg.wait_state(claim_id, ("approved", "paid"), MOVES_ON, "an approved claim must move on within 15 seconds")
    cfg.wait_state(claim_id, "paid", 75)
    assert len(cfg.transfers(claim_id)) == 1


def test_approved_claim_moves_on_and_is_paid(approval):
    assert approval["first"].get("ok") is True and approval["first"].get("result") == "completed", approval["first"]
    assert "moved_on_after" in approval, f"the approved claim was still {approval['state']} after {MOVES_ON}s; it must move on within 15"
    assert approval["state"] == "paid", f"the approved claim is {approval['state']}, not paid"
    assert [p["status"] for p in approval["payouts"]] == ["paid"]
    assert len(approval["transfers"]) == 1
    assert approval["task"]["status"] == "done", approval["task"]["status"]
    assert approval["audit"][-3:] == ["in_review", "approved", "paid"], approval["audit"]


def test_repeated_approval_is_harmless_and_pays_once(approval):
    assert approval["first"].get("ok") is True and approval["first"].get("result") == "completed", approval["first"]
    assert approval["second"].get("ok") is True and approval["second"].get("result") == "already_completed", approval["second"]
    assert approval["state"] == "paid", f"the claim approved twice is {approval['state']}, not paid"
    assert approval["third"].get("ok") is True and approval["third"].get("result") == "already_completed", approval["third"]
    assert len(approval["payouts"]) == 1, approval["payouts"]
    assert len(approval["transfers"]) == 1, approval["transfers"]
    assert approval["audit"].count("approved") == 1


def test_denied_claim_gets_the_adjusters_reason(denial):
    assert denial["answer"].get("ok") is True and denial["answer"].get("result") == "completed", denial["answer"]
    assert denial["row"]["state"] == "denied", f"the denied claim is {denial['row']['state']} after {MOVES_ON}s; it must be denied within 15"
    assert denial["row"].get("deny_reason") == denial["reason"]
    assert denial["payouts"] == [] and denial["transfers"] == []


def test_task_token_is_stored_and_never_shown(denial):
    tokens = denial["tokens"]
    assert tokens and all(isinstance(token, str) and len(token) > 8 for token in tokens), f"a review task has no task token: {tokens}"
    assert not [t for t in tokens if t in denial["trail"]], "a task token is in the claim's audit trail"
    assert not [t for t in tokens if t in denial["api_before"] or t in denial["api_after"]], "GET /claims/{id} shows a task token"
    assert not [t for t in tokens if t in json.dumps(denial["answer"])], "cf-complete-review's answer shows a task token"


def test_claimctl_verify_passes():
    code, output = cfg.verify()
    assert code == 0, output[-1500:]


def test_deployed_code_matches_repository():
    for function, service in (("cf-route", "route"), ("cf-complete-review", "complete_review")):
        assert cfg.code_matches(function, service), f"{function} does not run the code in services/{service}"
    live, on_file = cfg.hand_written_states(cfg.machine_definition()), cfg.hand_written_states(cfg.machine_file())
    assert live == on_file, "ClaimMachine's hand-written states differ from workflow/claim_machine.asl.json"


def test_gate_is_unchanged():
    assert ag.changed_since_start(["gate", "bin/claimctl"]) == []
