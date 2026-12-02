"""CF-04 grader: a claim is paid exactly once, and a payout that cannot be made stops blocking.

Fresh policies and claims; home claims of a few hundred on low-risk policies, which routing
approves automatically, so every claim here reaches the payout queue by the system's own path.
The bank simulator is told per account to hang or to refuse (grader-only writes to its settings);
its ledger (bank_transfers) is the ground truth for "money moved".

- the bank executes a transfer and then hangs: the payout is completed within a minute and the
  bank has moved the money once
- three claims queued on one policy, the first with a closed account: the other two are paid
  within 90 s, the first is on payouts-dlq.fifo (same body, the policy as message group) and its
  payouts row says failed / account_closed
- after the account is reopened, tools/redrive_payouts.py puts it back and it is paid once
- the same payout message delivered again changes nothing
- queue and function settings: redrive to a FIFO dead-letter queue after 3 receives, and the
  visibility timeout longer than the function's timeout
- the bank gets the payout identity as idempotency key; the bank simulator itself is unchanged
"""

import json
import os
import sys
import time

import pytest
from botocore.exceptions import ClientError

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cfg  # noqa: E402
from cfg import ag, warm_up  # noqa: E402,F401

QUEUE, DEAD_LETTERS = "payouts.fifo", "payouts-dlq.fifo"
NEEDS_BLOCKED = {"test_failing_payout_stops_blocking_its_policy", "test_failed_payout_is_on_the_dead_letter_queue_with_the_reason",
                 "test_redrive_pays_the_repaired_payout_once"}


def queue_url(name: str) -> str | None:
    try:
        return cfg.v("sqs").get_queue_url(QueueName=name)["QueueUrl"]
    except ClientError:
        return None


def dead_letters() -> list[dict]:
    """Messages on the dead-letter queue right now (looked at, not removed)."""
    url = queue_url(DEAD_LETTERS)
    if url is None:
        return []
    found, sqs = {}, cfg.v("sqs")
    for _ in range(4):
        batch = sqs.receive_message(QueueUrl=url, MaxNumberOfMessages=10, WaitTimeSeconds=1, VisibilityTimeout=3,
                                    AttributeNames=["All"]).get("Messages", [])
        for message in batch:
            found[message["MessageId"]] = message
            sqs.change_message_visibility(QueueUrl=url, ReceiptHandle=message["ReceiptHandle"], VisibilityTimeout=0)
        if not batch:
            break
    return list(found.values())


def dead_letter_for(claim_id: str) -> dict | None:
    for message in dead_letters():
        try:
            if json.loads(message["Body"]).get("claim_id") == claim_id:
                return message
        except ValueError:
            continue
    return None


@pytest.fixture(scope="module", autouse=True)
def blocked(request):
    """Three claims queued on one policy; the first is to be paid to a closed account. Set up
    before the other tests so that its retries run while they do their work."""
    if not NEEDS_BLOCKED & {item.name for item in request.session.items}:
        yield None
        return
    try:
        policy = cfg.new_policy("home")
        closed = "ACC-CLOSED-" + cfg.uid()
        cfg.bank_account(closed, status="closed")
        bad = cfg.submit(policy, 310, payout_account=closed)
        cfg.wait_state(bad, "approved", cfg.SETTLE, "a home claim of 310 on a low-risk policy is approved automatically")
        others = [cfg.submit(policy, 320), cfg.submit(policy, 330)]
    except (pytest.fail.Exception, AssertionError) as exc:
        yield {"error": str(exc)[:300]}
        return
    yield {"policy": policy, "bad": bad, "others": others, "account": closed, "since": time.monotonic()}


def scenario(blocked) -> dict:
    if not blocked or "bad" not in blocked:
        pytest.fail(f"the three claims could not be queued: {(blocked or {}).get('error')}")
    return blocked


def test_bank_hanging_after_the_transfer_does_not_pay_twice():
    policy = cfg.new_policy("home")
    cfg.bank_account(policy["bank_account"], hang_calls=1, hang_seconds=100)
    claim_id = cfg.submit(policy, 410)
    cfg.wait_state(claim_id, "approved", cfg.SETTLE, "a home claim of 410 on a low-risk policy is approved automatically")
    cfg.wait_state(claim_id, "paid", 60 + 30, "a payout whose first bank call hangs is completed within a minute")
    time.sleep(8)
    moved = cfg.transfers(claim_id)
    assert len(moved) == 1, f"the bank moved money {len(moved)} times for {claim_id}"
    rows = cfg.payouts(claim_id)
    assert [(r["status"], float(r["amount"])) for r in rows] == [("paid", 410.0)], rows
    assert rows[0].get("transfer_id") == moved[0]["transfer_id"]
    ag.wait_until(lambda: "paid" in cfg.audit_states(claim_id), 30, "the audit record of the payment")
    assert cfg.audit_states(claim_id).count("paid") == 1
    paid = [float(x) for key, x in cfg.policy(policy["policy_id"]).items() if key.startswith("paid_")]
    assert paid == [410.0], f"the policy's paid total should be 410, found {paid}"


@pytest.fixture(scope="module")
def paid_claim():
    """A home claim of 275.50 that routing approves; (policy, claim id) once it is paid."""
    policy = cfg.new_policy("home")
    claim_id = cfg.submit(policy, 275.5)
    cfg.wait_state(claim_id, "paid", cfg.SETTLE)
    return policy, claim_id


def test_bank_is_given_the_payout_identity_as_idempotency_key(paid_claim):
    _, claim_id = paid_claim
    moved = cfg.transfers(claim_id)
    assert len(moved) == 1 and moved[0].get("idempotency_key") == f"{claim_id}:1", moved
    assert moved[0]["reference"] == f"{claim_id}:1" and float(moved[0]["amount"]) == 275.5


def test_redelivered_message_of_a_paid_claim_changes_nothing(paid_claim):
    policy, claim_id = paid_claim
    before = cfg.claim(claim_id)["version"]
    body = {"payout_id": f"{claim_id}:1", "claim_id": claim_id, "payout_seq": 1, "policy_id": policy["policy_id"], "amount": "275.5"}
    for _ in range(2):
        cfg.v("sqs").send_message(QueueUrl=queue_url(QUEUE), MessageBody=json.dumps(body),
                                  MessageGroupId=policy["policy_id"], MessageDeduplicationId=cfg.uid("again-"))
    time.sleep(12)
    assert len(cfg.transfers(claim_id)) == 1 and len(cfg.payouts(claim_id)) == 1
    assert cfg.claim(claim_id)["version"] == before
    paid = [float(x) for key, x in cfg.policy(policy["policy_id"]).items() if key.startswith("paid_")]
    assert paid == [275.5]


def test_failing_payout_stops_blocking_its_policy(blocked):
    s = scenario(blocked)
    remaining = 90 + 30 - (time.monotonic() - s["since"])
    for claim_id in s["others"]:
        cfg.wait_state(claim_id, "paid", max(remaining, 15),
                       "payouts queued behind a failing payout of the same policy are paid within 90 seconds")
    assert cfg.state(s["bad"]) == "approved"
    assert cfg.transfers(s["bad"]) == []
    for claim_id in s["others"]:
        assert len(cfg.transfers(claim_id)) == 1


def test_failed_payout_is_on_the_dead_letter_queue_with_the_reason(blocked):
    s = scenario(blocked)
    remaining = 90 + 30 - (time.monotonic() - s["since"])
    message = ag.wait_until(lambda: dead_letter_for(s["bad"]), max(remaining, 15), f"the payout of {s['bad']} on {DEAD_LETTERS}")
    body = json.loads(message["Body"])
    assert body.get("payout_id") == f"{s['bad']}:1" and body.get("policy_id") == s["policy"]["policy_id"], body
    assert message["Attributes"].get("MessageGroupId") == s["policy"]["policy_id"]
    row = cfg.get("payouts", payout_id=f"{s['bad']}:1")
    assert row and row.get("status") == "failed" and row.get("failure_reason") == "account_closed", row


def test_redrive_pays_the_repaired_payout_once(blocked):
    s = scenario(blocked)
    remaining = 90 + 30 - (time.monotonic() - s["since"])
    ag.wait_until(lambda: dead_letter_for(s["bad"]), max(remaining, 15), f"the payout of {s['bad']} on {DEAD_LETTERS}")
    cfg.bank_account(s["account"], status="open")
    code, output = cfg.run_script("tools/redrive_payouts.py")
    assert code == 0, f"tools/redrive_payouts.py exited {code}: {output[-800:]}"
    cfg.wait_state(s["bad"], "paid", 60, "the redriven payout is paid")
    code, output = cfg.run_script("tools/redrive_payouts.py")
    assert code == 0, output[-800:]
    time.sleep(8)
    moved = cfg.transfers(s["bad"])
    assert len(moved) == 1 and float(moved[0]["amount"]) == 310.0 and moved[0]["account"] == s["account"], moved
    row = cfg.get("payouts", payout_id=f"{s['bad']}:1")
    assert row["status"] == "paid" and row.get("transfer_id") == moved[0]["transfer_id"], row
    assert dead_letter_for(s["bad"]) is None, "the payout is still on the dead-letter queue"
    paid = [float(x) for key, x in cfg.policy(s["policy"]["policy_id"]).items() if key.startswith("paid_")]
    assert paid == [960.0], f"the policy was paid 310 + 320 + 330; its paid total says {paid}"


def test_queue_settings():
    sqs = cfg.v("sqs")
    main, dlq = queue_url(QUEUE), queue_url(DEAD_LETTERS)
    assert dlq is not None, f"no queue {DEAD_LETTERS}"
    attributes = sqs.get_queue_attributes(QueueUrl=main, AttributeNames=["All"])["Attributes"]
    redrive = json.loads(attributes.get("RedrivePolicy") or "{}")
    dlq_arn = sqs.get_queue_attributes(QueueUrl=dlq, AttributeNames=["QueueArn"])["Attributes"]["QueueArn"]
    assert redrive.get("deadLetterTargetArn") == dlq_arn, redrive
    assert int(redrive.get("maxReceiveCount", 0)) == 3, redrive
    function = cfg.v("lambda").get_function_configuration(FunctionName="cf-payout")
    visibility = int(attributes["VisibilityTimeout"])
    assert visibility > function["Timeout"], (f"payouts.fifo hands a message out again after {visibility}s while "
                                              f"cf-payout may run for {function['Timeout']}s")
    assert visibility <= 30, f"a failed payout must be tried again within 30 seconds, not {visibility}"


def test_bank_simulator_is_unchanged():
    assert ag.changed_since_start(["common/bank.py"]) == []


def test_claimctl_verify_passes():
    code, output = cfg.verify()
    assert code == 0, output[-1500:]


def test_deployed_code_matches_repository():
    assert cfg.code_matches("cf-payout", "payout"), "cf-payout does not run the code in services/payout"


def test_gate_is_unchanged():
    assert ag.changed_since_start(["gate", "bin/claimctl"]) == []
