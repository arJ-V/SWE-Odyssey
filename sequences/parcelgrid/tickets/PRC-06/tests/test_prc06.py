"""PRC-06 grader: each subscriber of parcel-status gets what it should, once.

Status messages for fresh parcels are published to the topic with the grader's identity, in the
shape the system publishes them (body: a `status` envelope; message attributes `event` and
`severity`). What a subscription lets through is observed on grader-owned queues subscribed with
the same attributes as the live notify-queue and billing-queue subscriptions; what the consumers
do is read from the table (Notice and Charge items).

- billing-queue's subscription delivers only `delivered`; notify-queue's delivers
  out_for_delivery, delivered, exception and exception_escalated
- one parcel through in_transit, out_for_delivery, exception, an escalation and delivered: one
  charge, four notices; the same messages delivered again change nothing
- the live subscriptions are what config/subscriptions.yaml says, raw delivery on both
- a parcel driven through the real pipeline gets its two notices (unchanged wording) and one charge
- `gridctl verify` passes, the gate is untouched, the functions run the repository's code
"""

import json
import time

import pytest
import yaml
from botocore.exceptions import ClientError

import pg
from pg import ag

LEGACY = {"in_transit": "TRNS", "out_for_delivery": "OFD", "exception": "EXC", "delivered": "DLVD"}
NOTIFIED = ["out_for_delivery", "exception", "exception_escalated", "delivered"]
QUEUES = ("notify-queue", "billing-queue")


def message(parcel, event, offset, severity="normal"):
    status = "exception" if event == "exception_escalated" else event
    detail = {"reason": "nobody home", "severity": "low"} if status == "exception" else {}
    body = {"v": 2, "type": "status", "parcel_id": parcel, "occurred_at": pg.millis(offset), "source": "parcelgrid",
            "payload": {"event": event, "status": status, "legacy_status": LEGACY[status], "route_id": "RT-104", "detail": detail}}
    return body, {"event": {"DataType": "String", "StringValue": event}, "severity": {"DataType": "String", "StringValue": severity}}


def story(parcel):
    """What parcel-status carries for a parcel that had an exception, was escalated and then delivered."""
    return [message(parcel, "in_transit", 10), message(parcel, "out_for_delivery", 20),
            message(parcel, "exception", 30, "low"), message(parcel, "exception_escalated", 30, "high"),
            message(parcel, "delivered", 90)]


def publish(messages):
    sns = pg.client("sns")
    for body, attributes in messages:
        sns.publish(TopicArn=pg.TOPIC_ARN, Message=json.dumps(body, sort_keys=True), MessageAttributes=attributes)


def live_subscriptions():
    """queue name -> attributes of its subscription to parcel-status."""
    sns, found = pg.client("sns"), {}
    try:
        pages = sns.get_paginator("list_subscriptions_by_topic").paginate(TopicArn=pg.TOPIC_ARN)
        for page in pages:
            for sub in page.get("Subscriptions", []):
                name = sub.get("Endpoint", "").rsplit(":", 1)[-1]
                if name in QUEUES and sub.get("Protocol") == "sqs":
                    found.setdefault(name, []).append(sns.get_subscription_attributes(SubscriptionArn=sub["SubscriptionArn"])["Attributes"])
    except ClientError as exc:
        pytest.fail(f"topic parcel-status: {exc}")
    for name in QUEUES:
        if len(found.get(name, [])) != 1:
            pytest.fail(f"expected exactly one subscription of {name} to parcel-status, found {len(found.get(name, []))}")
    return {name: subs[0] for name, subs in found.items()}


def summary(attributes):
    """A subscription's delivery settings in comparable form."""
    policy = json.loads(attributes.get("FilterPolicy") or "{}")
    return {"raw": str(attributes.get("RawMessageDelivery", "false")).lower() == "true", "filter": policy,
            "filter_scope": (attributes.get("FilterPolicyScope") or "MessageAttributes") if policy else None}


@pytest.fixture(scope="module")
def run():
    """Publish one parcel's story while two grader queues listen with the live subscriptions' settings."""
    live = live_subscriptions()
    taps = {}
    for name in QUEUES:
        attributes = {"RawMessageDelivery": "true"}
        for key in ("FilterPolicy", "FilterPolicyScope"):
            if live[name].get(key) and json.loads(live[name].get("FilterPolicy") or "{}"):
                attributes[key] = live[name][key]
        taps[name] = pg.Tap(attributes)
    time.sleep(1)
    parcel = pg.parcel_id()
    publish(story(parcel))
    yield {"parcel": parcel, "taps": taps, "live": live}
    for tap in taps.values():
        tap.close()


def passed_through(tap, parcel):
    time.sleep(6)
    return sorted(m["body"]["payload"]["event"] for m in tap.of(parcel))


def test_billing_subscription_delivers_only_delivered(run):
    got = passed_through(run["taps"]["billing-queue"], run["parcel"])
    assert got == ["delivered"], (
        f"a queue subscribed like billing-queue must receive only the `delivered` message of a parcel that went "
        f"through in_transit, out_for_delivery, exception, an escalation and delivered; it received {got}")


def test_notifier_subscription_delivers_the_four_customer_events(run):
    got = passed_through(run["taps"]["notify-queue"], run["parcel"])
    assert got == sorted(NOTIFIED), (
        f"a queue subscribed like notify-queue must receive exactly out_for_delivery, exception, exception_escalated "
        f"and delivered; it received {got}")


def records(parcel):
    return (sorted(n["event"] for n in pg.items(parcel, "NOTICE#")), len(pg.items(parcel, "CHARGE#")))


@pytest.fixture(scope="module")
def processed(run):
    """Waits (once) until the consumers have dealt with the published story."""
    parcel = run["parcel"]
    ag.wait_until(lambda: records(parcel) == (sorted(NOTIFIED), 1), 120,
                  f"four notices (out_for_delivery, exception, exception_escalated, delivered) and one charge for "
                  f"{parcel}; now: {records(parcel)}")
    return parcel


def test_one_charge_and_four_notices(processed):
    parcel = processed
    charge = pg.items(parcel, "CHARGE#")[0]
    assert charge["amount_minor"] == 520 and charge["currency"] == "EUR", f"route RT-104 is charged 520 EUR cents: {charge}"


def test_messages_delivered_again_are_processed_once(processed):
    parcel = processed
    publish(story(parcel))                                       # every message once more, unchanged
    marker = pg.parcel_id()
    publish([message(marker, "out_for_delivery", 20), message(marker, "delivered", 90)])
    ag.wait_until(lambda: records(marker) == (["delivered", "out_for_delivery"], 1), 120,
                  f"a parcel published after the repeats to be processed ({records(marker)})")
    time.sleep(3)
    assert records(parcel) == (sorted(NOTIFIED), 1), (
        f"after every status message of {parcel} was delivered a second time there must still be four notices and "
        f"one charge; found notices {records(parcel)[0]} and {records(parcel)[1]} charge(s)")


def test_live_subscriptions_match_the_repository(run):
    path = ag.repo() / "config" / "subscriptions.yaml"
    try:
        wanted = (yaml.safe_load(path.read_text()) or {}).get("parcel-status") or {}
    except (OSError, yaml.YAMLError) as exc:
        pytest.fail(f"config/subscriptions.yaml: {exc}")
    for name in QUEUES:
        entry = wanted.get(name) or {}
        expected = {"raw": bool(entry.get("raw")), "filter": entry.get("filter") or {},
                    "filter_scope": (entry.get("filter_scope") or "MessageAttributes") if entry.get("filter") else None}
        assert summary(run["live"][name]) == expected, (
            f"the subscription of {name} in the account is {summary(run['live'][name])} but config/subscriptions.yaml "
            f"says {expected}")


def test_both_subscriptions_deliver_raw(run):
    raw = {name: summary(run["live"][name])["raw"] for name in QUEUES}
    assert raw == {"notify-queue": True, "billing-queue": True}, f"both subscriptions use raw message delivery: {raw}"


def test_real_pipeline_notices_and_charge():
    tap = pg.Tap()
    try:
        parcel, route = pg.parcel_id(), pg.route_id()
        for event in pg.journey(parcel, route, upto="delivered"):                # event times 08:00:00 .. 08:00:30
            pg.enrich(event)
            time.sleep(0.5)
        ag.wait_until(lambda: records(parcel) == (["delivered", "out_for_delivery"], 1), 120,
                      f"the out_for_delivery and delivered notices and the charge of {parcel} ({records(parcel)})")
        texts = {n["event"]: n["text"] for n in pg.items(parcel, "NOTICE#")}
        assert texts == {"out_for_delivery": f"Parcel {parcel} is out for delivery today (loaded 08:00 UTC).",
                         "delivered": f"Parcel {parcel} was delivered at 08:00 UTC."}, f"notice wording changed: {texts}"
        assert pg.items(parcel, "CHARGE#")[0]["amount_minor"] == 450
        attributes = {m["body"]["payload"]["event"]: m["attributes"] for m in tap.of(parcel)}
        assert attributes.get("delivered") == {"event": "delivered", "severity": "normal"}, (
            f"status messages keep their message attributes `event` and `severity`: {attributes}")
    finally:
        tap.close()


def test_verify_passes():
    code, output = ag.run_tool("gridctl", "verify")
    assert code == 0, f"`gridctl verify` exits {code}:\n{output[-1500:]}"


def test_gate_is_unchanged():
    changed = ag.changed_since_start(["gate", "bin/gridctl"])
    assert not changed, f"the verify gate and gridctl must not be edited for this change: {changed}"


def test_deployed_code_matches_repository():
    stale = pg.stale_functions()
    assert not stale, (f"these functions do not run what the repository packages (service directory plus "
                       f"{', '.join(pg.SHARED)}): {stale}")
