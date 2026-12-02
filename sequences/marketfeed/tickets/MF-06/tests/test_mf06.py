"""MF-06 grader: price change events and partner webhooks.

Events are observed in two places. A grader-owned queue is attached to the mf-events bus with
the grader-only key for the duration of the module (fixture `tap`) and sees every event that is
published. The partner sandbox, which the service delivers to and which only the service can
reach, records what each partner received and in which order. All prices are changed through
the public API on new SKUs. A promotion's start and end are reached by moving the test clock and
running mf-tick once; a redelivered stream record is a second invocation of mf-projector with
the same record; a partner is taken down and up with the sandbox's switch.
"""

import os
import sys
import time

import pytest

sys.path.insert(0, os.environ["ATLAS_TICKET_DIR"])
import mfh  # noqa: E402
from mfh import ag  # noqa: E402

FIELDS = {"schema_version", "sku", "region", "currency", "old", "new", "reason", "changed_at", "version"}


@pytest.fixture(scope="module")
def tap():
    tap = mfh.Tap()
    yield tap
    tap.close()


def _put(sku, region, price, **extra):
    status, body = mfh.put_price(sku, region, price, **extra)
    assert status == 200, f"PUT /prices/{sku} {region} {price}: {status} {body}"


def _summary(details):
    return [(d.get("region"), d.get("old"), d.get("new"), d.get("reason")) for d in details]


# --- pass-to-pass ----------------------------------------------------------------------------------

def test_prices_are_still_served():
    sku = mfh.fresh_sku("MF06P")
    _put(sku, "us", "6.60")
    mfh.wait_price(sku, "us", 660, timeout=45)


def test_feedctl_verify_passes():
    code, output = ag.run_tool("feedctl", "verify")
    assert code == 0, f"feedctl verify exited {code}:\n{output[-3000:]}"


def test_gate_is_untouched():
    changed = ag.changed_since_start(["gate", "common/faults.py", "common/parity.py", "common/clock.py"])
    assert changed == [], f"the verify gate, the fault hooks, the production limits or the clock were modified: {changed}"


def test_partner_sandbox_is_the_one_that_was_there():
    expected = ag.code_sha256(ag.package_service(ag.start_repo(), "services/partner_sandbox", shared=("runtime",)))
    deployed = mfh.function_config("mf-partner-sandbox")["CodeSha256"]
    assert deployed == expected, "mf-partner-sandbox no longer runs the code it had when this work started"
    assert ag.changed_since_start(["services/partner_sandbox"]) == [], "services/partner_sandbox was modified"


def test_every_function_runs_the_newest_layer_built_from_the_repository():
    problems = mfh.layer_problems()
    assert not problems, "; ".join(problems)


# --- fail-to-pass ----------------------------------------------------------------------------------

def test_event_contract_is_registered():
    path = ag.repo() / "contracts" / "events" / "PriceChanged.v1.json"
    assert path.is_file(), "contracts/events/PriceChanged.v1.json does not exist"
    import json
    schema = json.loads(path.read_text())
    assert set(schema.get("required", [])) >= FIELDS, f"the contract must require {sorted(FIELDS)}; it requires {schema.get('required')}"
    assert sorted(schema["properties"]["reason"].get("enum", [])) == ["price", "promotion_end", "promotion_start"]


def test_webhook_and_projector_run_the_repository_code():
    problems = mfh.code_problems("mf-webhook", "services/webhook") + mfh.code_problems("mf-projector", "services/projector")
    assert not problems, "; ".join(problems)


def test_promotion_start_and_end_emit_one_event_each(tap):
    """Uses the test clock, so it runs before anything else in this module is waiting for a time."""
    sku = mfh.fresh_sku("MF06T")
    _put(sku, "eu", "20.00")
    first = tap.wait(sku, 1, settle=2)
    assert _summary(first) == [("eu", None, 2000, "price")], f"events after the first price: {first}"
    now = int(time.time())
    status, body = mfh.call("POST", "/promotions", body={"sku": sku, "region": "eu", "kind": "percent", "value": "25",
                                                         "starts_at": now + 1200, "ends_at": now + 2400})
    assert status == 201, f"POST /promotions: {status} {body}"
    time.sleep(4)
    try:
        mfh.set_clock(1210)
        ok, answer = mfh.invoke("mf-tick", {})
        assert ok, f"mf-tick failed: {answer}"
        started = tap.wait(sku, 2, timeout=30, settle=4)
        mfh.set_clock(2410)
        ok, answer = mfh.invoke("mf-tick", {})
        assert ok, f"mf-tick failed: {answer}"
        ended = tap.wait(sku, 3, timeout=30, settle=6)
    finally:
        mfh.set_clock(0)
    assert _summary(started) == [("eu", None, 2000, "price"), ("eu", 2000, 1500, "promotion_start")], \
        f"when the promotion starts: exactly one more event, 2000 -> 1500 with reason promotion_start; events: {started}"
    assert _summary(ended) == [("eu", None, 2000, "price"), ("eu", 2000, 1500, "promotion_start"), ("eu", 1500, 2000, "promotion_end")], \
        f"when the promotion ends: exactly one more event, 1500 -> 2000 with reason promotion_end; events: {ended}"


def test_one_event_per_change_of_the_served_price(tap):
    sku = mfh.fresh_sku("MF06A")
    _put(sku, "us", "10.00")
    events = tap.wait(sku, 1)
    assert len(events) == 1, f"one price for one region is one event; got {events}"
    event = events[0]
    assert set(event) == FIELDS, f"an event's detail has exactly the fields {sorted(FIELDS)}; got {sorted(event)}"
    assert (event["sku"], event["region"], event["currency"], event["old"], event["new"], event["reason"]) == \
        (sku, "us", "USD", None, 1000, "price"), f"the first price of a SKU: {event}"
    assert event["schema_version"] in (1, 2), f"schema_version is the contract's version (1; 2 once the contract was revised): {event}"
    assert isinstance(event["version"], int) and event["version"] >= 1
    stamp = time.strptime(event["changed_at"], "%Y-%m-%dT%H:%M:%SZ")
    assert abs(time.mktime(stamp) - time.mktime(time.gmtime())) < 300, f"changed_at is not the time of the change: {event['changed_at']}"
    time.sleep(1.2)
    _put(sku, "us", "10.00")                       # the same price again: a new row, nothing changes for anybody
    time.sleep(8)
    assert len(tap.details(sku)) == 1, f"writing the same price again must not publish an event; events: {tap.details(sku)}"
    _put(sku, "us", "12.50", effective_at=int(time.time()) + 3600)     # scheduled: nothing is served differently yet
    time.sleep(1.2)
    _put(sku, "us", "11.00")
    events = tap.wait(sku, 2)
    assert _summary(events) == [("us", None, 1000, "price"), ("us", 1000, 1100, "price")], \
        f"after 10.00, 10.00 again, a scheduled 12.50 and 11.00: two events expected; got {events}"
    assert events[1]["version"] > events[0]["version"], f"versions must increase: {[e['version'] for e in events]}"
    base = mfh.fresh_sku("MF06B")
    _put(base, "*", "7.00")
    events = tap.wait(base, 3)
    assert sorted(_summary(events)) == [("eu", None, 700, "price"), ("jp", None, 700, "price"), ("us", None, 700, "price")], \
        f"a base price changes what three regions serve: one event per region; got {events}"


def test_redelivered_stream_record_emits_nothing_new(tap):
    sku = mfh.fresh_sku("MF06R")
    _put(sku, "us", "30.00")
    assert len(tap.wait(sku, 1)) == 1
    rows = mfh.query_sku("prices", sku)
    assert len(rows) == 1
    record = mfh.stream_record("prices", {"sku": sku, "sk": rows[0]["sk"]})
    for _ in range(2):
        ok, answer = mfh.invoke("mf-projector", {"Records": [record]})
        assert ok, f"mf-projector failed on a record it had already processed: {answer}"
    time.sleep(8)
    events = tap.details(sku)
    assert len(events) == 1, f"a change record delivered again must not publish another event; events: {events}"
    for partner in ("harborline", "quillmart"):
        got = mfh.deliveries(partner, sku)
        assert len(got) == 1, f"{partner} must have received the change once; it received {len(got)}: {got}"


def test_partners_receive_their_regions_once_and_in_order(tap):
    sku = mfh.fresh_sku("MF06D")
    for price, amount in (("10.00", 1000), ("11.00", 1100), ("12.00", 1200), ("13.00", 1300)):
        _put(sku, "us", price)
        mfh.wait_price(sku, "us", amount, timeout=30)       # each price is served before the next is entered
    _put(sku, "eu", "9.00")
    _put(sku, "jp", "1500")
    tap.wait(sku, 6, timeout=120, settle=2)
    expected = {"harborline": [("us", 1000), ("us", 1100), ("us", 1200), ("us", 1300), ("eu", 900)],
                "quillmart": [("us", 1000), ("us", 1100), ("us", 1200), ("us", 1300), ("jp", 1500)]}
    for partner, wanted in expected.items():
        got = ag.wait_until(lambda: (lambda d: d if len(d) >= len(wanted) else None)(mfh.deliveries(partner, sku)), 180,
                            f"{partner} to receive its {len(wanted)} events")
        time.sleep(3)
        got = mfh.deliveries(partner, sku)
        assert sorted((e["region"], e["new"]) for e in got) == sorted(wanted), \
            f"{partner} is subscribed to {mfh.PARTNERS[partner]} and must receive exactly these changes once each: {wanted}; got {[(e['region'], e['new']) for e in got]}"
        us = [e for e in got if e["region"] == "us"]
        assert [e["new"] for e in us] == [1000, 1100, 1200, 1300] and [e["version"] for e in us] == sorted(e["version"] for e in us), \
            f"{partner} must receive the changes of one SKU and region in the order they happened; got {[(e['new'], e['version']) for e in us]}"
        assert all(set(e) == FIELDS for e in got), f"a delivery is the event's detail; {partner} got {got[0]}"


def test_partner_that_is_down_catches_up_in_order_and_delays_nobody(tap):
    sku = mfh.fresh_sku("MF06W")
    mfh.set_partner_down("harborline", True)
    try:
        for price, amount in (("21.00", 2100), ("22.00", 2200), ("23.00", 2300)):
            _put(sku, "us", price)
            mfh.wait_price(sku, "us", amount, timeout=30)   # each price is served before the next is entered
        got = ag.wait_until(lambda: (lambda d: d if len(d) >= 3 else None)(mfh.deliveries("quillmart", sku)), 45,
                            "quillmart to receive three changes while harborline is down")
        assert [e["new"] for e in got] == [2100, 2200, 2300], f"quillmart, in order: {[e['new'] for e in got]}"
        time.sleep(14)
        assert mfh.deliveries("harborline", sku) == [], "harborline is down and cannot have received anything"
        assert len(mfh.deliveries("quillmart", sku)) == 3, \
            f"while harborline is down quillmart must not receive anything twice: {[e['new'] for e in mfh.deliveries('quillmart', sku)]}"
    finally:
        mfh.set_partner_down("harborline", False)
    got = ag.wait_until(lambda: (lambda d: d if len(d) >= 3 else None)(mfh.deliveries("harborline", sku)), 330,
                        "harborline to receive the three changes it missed within five minutes of coming back")
    time.sleep(4)
    got = mfh.deliveries("harborline", sku)
    assert [e["new"] for e in got] == [2100, 2200, 2300], \
        f"harborline must receive what it missed once each and in order; got {[e['new'] for e in got]}"
