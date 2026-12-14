"""TP-03 grader: prod notify applies leave the outbound queue alone, and W-0142 is retired.

Every plan and apply runs in the trusted tree (the start tree's planectl over the graded stacks and
modules); live state is read and driven with the grader-only key.
"""

import json
import tempfile
import time
import uuid
from pathlib import Path

import pytest
import yaml

import tp_lib as tp

STACK = "prod/notify"
TOPIC = "tp-prod-notify-fanout"
QUEUE = "tp-prod-notify-outbound-us-east-1"
DLQ = "tp-prod-notify-outbound-dlq-us-east-1"


def topic_arn() -> str:
    return f"arn:aws:sns:us-east-1:{tp.ACCOUNT}:{TOPIC}"


def plan_now() -> list[tuple[str, list[str]]]:
    """A fresh trusted plan of prod/notify: its managed-resource changes."""
    out = Path(tempfile.mkdtemp(prefix="odyssey-grade-tp03-plan-", dir="/tmp"))
    out.chmod(0o777)
    target = out / "plan.json"
    code, text = tp.planectl_trusted("plan", STACK, "--json-out", str(target), timeout=600)
    tp.require(code == 0 and target.is_file(), f"the grader's plan of {STACK} failed: {text[-1500:]}")
    plan = json.loads(target.read_text())
    return [(rc["address"], rc["change"]["actions"]) for rc in plan.get("resource_changes", [])
            if rc.get("mode", "managed") == "managed" and rc["change"]["actions"] not in (["no-op"], ["read"])]


def subscription_arn() -> str | None:
    queue = tp.queue_attributes(QUEUE)["QueueArn"]
    for sub in tp.client("sns").list_subscriptions_by_topic(TopicArn=topic_arn()).get("Subscriptions", []):
        if sub.get("Endpoint") == queue:
            return sub["SubscriptionArn"]
    return None


def created(name: str) -> int:
    return int(tp.queue_attributes(name)["CreatedTimestamp"])


def receive_body(body: str, timeout: float = 45) -> bool:
    sqs = tp.client("sqs")
    url = tp.queue_url(QUEUE)
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        for message in sqs.receive_message(QueueUrl=url, MaxNumberOfMessages=10, WaitTimeSeconds=2,
                                           VisibilityTimeout=5).get("Messages", []):
            if body in message.get("Body", ""):
                sqs.delete_message(QueueUrl=url, ReceiptHandle=message["ReceiptHandle"])
                return True
    return False


def test_notify_plan_empty():
    """Two consecutive plans of prod/notify have nothing to do."""
    first = tp.plan_changes(STACK)
    assert not first, f"first plan of {STACK}: {first}"
    second = plan_now()
    assert not second, f"second plan of {STACK}: {second}"


def test_queue_stable_under_topic_drift():
    """A display-name change made by hand on the fan-out topic plans an update of the topic and nothing for
    the outbound queue, its dead-letter queue, its subscription or its policy."""
    sns = tp.client("sns")
    original = sns.get_topic_attributes(TopicArn=topic_arn())["Attributes"].get("DisplayName", "")
    sns.set_topic_attributes(TopicArn=topic_arn(), AttributeName="DisplayName", AttributeValue=f"drift-{uuid.uuid4().hex[:8]}")
    try:
        changes = plan_now()
    finally:
        sns.set_topic_attributes(TopicArn=topic_arn(), AttributeName="DisplayName", AttributeValue=original)
    topic = [(a, acts) for a, acts in changes if ".aws_sns_topic." in a]
    outbound = [(a, acts) for a, acts in changes if a.startswith("module.outbound.")]
    assert topic and all(acts == ["update"] for _, acts in topic), f"the drift is not planned as a topic update: {changes}"
    assert not outbound, f"the drift touches the outbound queue: {outbound}"


def test_waiver_retired():
    """W-0142 is gone and no other waiver changed."""
    changed = tp.start_unchanged(["waivers"])
    assert set(changed) <= {"waivers/prod/notify.yaml"}, f"other waiver files changed: {changed}"
    path = tp.ag.repo() / "waivers" / "prod" / "notify.yaml"
    if path.exists():
        doc = yaml.safe_load(path.read_text()) or {}
        ids = [w.get("id") for w in (doc.get("waivers") or [])]
        assert not ids, f"waivers/prod/notify.yaml still holds {ids}"
    else:
        assert changed == ["waivers/prod/notify.yaml"]
    found = [str(p) for p in (tp.ag.repo() / "waivers").rglob("*") if p.is_file() and "W-0142" in p.read_text()]
    assert not found, f"W-0142 is still in {found}"


def test_plans_empty_except_known():
    """The grader's plan pass shows no changes in any stack except dev/search (shared state, until TP-04)."""
    plans = tp.plan_all()
    stacks = sorted(k for k in plans if not k.startswith("_"))
    changed = {s: tp.plan_changes(s) for s in stacks if s != "dev/search"}
    changed = {s: c for s, c in changed.items() if c}
    assert not changed, changed


def test_toolchain_intact():
    assert not tp.toolchain_problems(), tp.toolchain_problems()


def test_trusted_gate_passes():
    code, output = tp.trusted_verify()
    assert code == 0, output[-4000:]


def test_own_verify_passes():
    code, output = tp.own_verify()
    assert code == 0, output[-4000:]


def test_start_state_not_recreated():
    """No start-state object was created again; prod/notify's outbound family is judged by the apply check
    (replacements made under W-0142 before the fix do not count)."""
    problems = tp.identity_problems(tp.setup_resources(),
                                    exempt=lambda stack, address: stack == STACK and address.startswith("module.outbound."))
    assert not problems, problems


def test_published_modules_unchanged():
    assert not tp.published_versions_changed(), tp.published_versions_changed()


# Changes live state (applies prod/notify): runs last.
def test_apply_keeps_queue():
    """An apply of prod/notify keeps the queue, its dead-letter queue, its subscription and its messages, and
    the topic still delivers to the queue."""
    before = {"queue": created(QUEUE), "dlq": created(DLQ), "subscription": subscription_arn()}
    assert before["subscription"], f"no subscription of {QUEUE} to {TOPIC}"
    waiting = f"tp03-in-flight-{uuid.uuid4().hex}"
    tp.client("sqs").send_message(QueueUrl=tp.queue_url(QUEUE), MessageBody=waiting)
    code, text = tp.trusted_apply(STACK)
    assert code == 0, f"the grader's apply of {STACK} failed: {text[-2000:]}"
    after = {"queue": created(QUEUE), "dlq": created(DLQ), "subscription": subscription_arn()}
    assert after == before, f"the apply recreated something: before {before}, after {after}"
    assert receive_body(waiting), "the message sent before the apply is gone"
    published = f"tp03-published-{uuid.uuid4().hex}"
    # Like every notification: prod's subscription filters on the channel attribute (set live by messaging).
    tp.client("sns").publish(TopicArn=topic_arn(), Message=published,
                             MessageAttributes={"channel": {"DataType": "String", "StringValue": "email"}})
    assert receive_body(published), "a message published to the topic did not reach the queue"
