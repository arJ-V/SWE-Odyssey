"""PRC-04 grader: envelope v2 next to v1, ordered by true event time.

Scans are handed to the deployed pg-enricher as Kinesis batches (fresh parcel ids), v1 and v2
mixed; results are read from the tracking API and the table. Status messages are handed to
pg-notifier as SQS records. The reference data set (loaded as v1) is checked after the migration.

- a v1 event at hh:mm:20Z and a v2 event at hh:mm:20.500Z for one parcel, sent in reverse:
  state and history follow event time
- the tracking API shows ISO-8601 UTC times (milliseconds only when there are any) and adds
  `local_time` when the scanner's zone is known
- stored events have a sort key with the normalised time (13-digit epoch milliseconds); the
  reference parcels keep every event, in order, and still take new events
- pg-notifier reads v1 and v2 status messages; a delivered v2 parcel is charged
- an exception that arrives as v2 still starts its timer and is escalated
- tools/emit_scan.py --v2
- `gridctl verify` passes, the gate is untouched, the functions run the repository's code
"""

import json
import re
import time
import uuid

import pytest
from botocore.exceptions import ClientError

import pg
from pg import ag

SORT_KEY = re.compile(r"^EVT#\d{13}#[a-z0-9][a-z0-9-]*#\d{6}$")
MACHINE_ARN = f"arn:aws:states:{ag.REGION}:{pg.ACCOUNT}:stateMachine:ExceptionMachine"
# Two parcels of the reference data set (services/seeder/dataset.py is deterministic).
SEEDED = {
    "PG-000243": [("registered", "2025-03-04T10:36:51Z", "booking", 1), ("in_transit", "2025-03-04T16:54:57Z", "hub-ham-h2", 2),
                  ("in_transit", "2025-03-04T21:47:55Z", "hub-ham-h2", 3), ("in_transit", "2025-03-05T06:09:26Z", "hub-bre-h1", 4),
                  ("in_transit", "2025-03-05T09:32:59Z", "depot-bre-d2", 5), ("out_for_delivery", "2025-03-05T14:27:17Z", "van-103-3", 6)],
    "PG-000112": [("registered", "2025-03-03T19:24:28Z", "booking", 1), ("in_transit", "2025-03-03T21:08:25Z", "hub-ham-h2", 2),
                  ("in_transit", "2025-03-04T05:55:51Z", "hub-old-s7", 3), ("in_transit", "2025-03-04T09:02:04Z", "depot-ham-d1", 4),
                  ("out_for_delivery", "2025-03-04T21:21:40Z", "van-102-5", 5)],
}
SEEDED_EVENTS = 1671            # events of the 300 reference parcels
SEEDED_IN_TRANSIT = "PG-000213"   # a reference parcel whose last event is an in_transit scan


@pytest.fixture(scope="module")
def tap():
    tap = pg.Tap()
    yield tap
    tap.close()


@pytest.fixture(scope="module")
def v2_exception(tap):
    """A parcel whose exception arrives as v2 and is followed by silence (started first: the wait is long)."""
    parcel, route = pg.parcel_id(), pg.route_id()
    pg.enrich(*pg.journey(parcel, route))                                         # v1, out_for_delivery at +20 s
    pg.enrich(pg.scan("exception", parcel, pg.millis(30.250), v=2, tz="Europe/Berlin", reason="nobody home", severity="low"))
    return {"parcel": parcel, "started": time.monotonic(), "tap": tap}


def test_v1_and_v2_events_order_by_true_event_time(v2_exception):
    parcel, route = pg.parcel_id(), pg.route_id()
    pg.enrich(pg.scan("registered", parcel, pg.iso(0), seq=1, route_id=route), pg.scan("in_transit", parcel, pg.iso(10), seq=2))
    pg.enrich(pg.scan("out_for_delivery", parcel, pg.millis(20.5), v=2, seq=4))   # ...:20.500Z, new firmware
    pg.enrich(pg.scan("in_transit", parcel, pg.iso(20), seq=3, facility="BRE-H1"))  # ...:20Z, old scanner, arrives late
    answer = pg.track(parcel)
    assert answer["status"] == "out_for_delivery", (
        f"the v2 event at {pg.iso(20)[:-1]}.500Z is later than the v1 event at {pg.iso(20)}; status is {answer['status']!r}")
    got = [(e["type"], e["occurred_at"]) for e in answer["history"]]
    wanted = [("registered", pg.iso(0)), ("in_transit", pg.iso(10)), ("in_transit", pg.iso(20)),
              ("out_for_delivery", pg.iso(20)[:-1] + ".500Z")]
    assert got == wanted, f"history must be in event-time order across envelope versions;\n got    {got}\n wanted {wanted}"
    assert answer["updated_at"] == pg.iso(20)[:-1] + ".500Z"
    # and the other way round: a v1 event that is later than a v2 event wins
    pg.enrich(pg.scan("delivered", parcel, pg.iso(22), seq=6))
    pg.enrich(pg.scan("out_for_delivery", parcel, pg.millis(21.75), v=2, seq=5))
    answer = pg.track(parcel)
    assert answer["status"] == "delivered" and [e["occurred_at"] for e in answer["history"]][-2:] == [
        pg.iso(21)[:-1] + ".750Z", pg.iso(22)], f"v1 after v2: {answer['status']}, {[e['occurred_at'] for e in answer['history']]}"


def test_tracking_times_and_local_time():
    parcel, route = pg.parcel_id(), pg.route_id()
    pg.enrich(pg.scan("registered", parcel, pg.iso(0), route_id=route),                              # v1
              pg.scan("in_transit", parcel, pg.millis(60), v=2, tz="Asia/Tokyo"),                    # v2, whole second, zone
              pg.scan("in_transit", parcel, pg.millis(120.25), v=2, facility="BRE-H1"),              # v2, no zone
              pg.scan("out_for_delivery", parcel, pg.millis(180.125), v=2, tz="America/New_York"))
    history = pg.track(parcel)["history"]
    assert [e["occurred_at"] for e in history] == ["2025-06-02T08:00:00Z", "2025-06-02T08:01:00Z",
                                                   "2025-06-02T08:02:00.250Z", "2025-06-02T08:03:00.125Z"], (
        f"event times are ISO-8601 UTC, with milliseconds only when there are any: {[e['occurred_at'] for e in history]}")
    assert [e.get("local_time") for e in history] == [None, "2025-06-02T17:01:00+09:00", None, "2025-06-02T04:03:00.125-04:00"], (
        f"`local_time` is the event time on the scanner's clock with its UTC offset, present only when the zone is "
        f"known: {[e.get('local_time') for e in history]}")


def test_stored_events_use_the_normalised_sort_key():
    parcel, route = pg.parcel_id(), pg.route_id()
    pg.enrich(pg.scan("registered", parcel, pg.iso(0), seq=7, source="scan-x", route_id=route),
              pg.scan("in_transit", parcel, pg.millis(10.5), v=2, seq=8, source="scan-y"))
    keys = [item["SK"] for item in pg.items(parcel, "EVT#")]
    assert keys == [f"EVT#{pg.millis(0):013d}#scan-x#000007", f"EVT#{pg.millis(10.5):013d}#scan-y#000008"], (
        f"event sort keys must be EVT#<13-digit epoch milliseconds>#<source>#<seq>; got {keys}")
    assert pg.state(parcel)["last_event_key"] == f"{pg.millis(10.5):013d}#scan-y#000008"


def test_reference_parcels_keep_their_history_after_migration():
    for parcel, wanted in SEEDED.items():
        got = [(e["type"], e["occurred_at"], e["source"], e["seq"]) for e in pg.track(parcel)["history"]][: len(wanted)]
        assert got == wanted, f"history of reference parcel {parcel} changed:\n got    {got}\n wanted {wanted}"
    events = pg.scan_table(FilterExpression="begins_with(PK, :p) AND begins_with(SK, :e)", ProjectionExpression="PK, SK",
                           ExpressionAttributeValues={":p": {"S": "PARCEL#"}, ":e": {"S": "EVT#"}})
    old = [f"{e['PK']} {e['SK']}" for e in events if not SORT_KEY.match(e["SK"])]
    assert not old, f"{len(old)} stored event(s) still have a sort key in the old form, e.g. {old[:3]}"
    seeded = [e for e in events if re.match(r"^PARCEL#PG-000([0-2]\d\d|300)$", e["PK"])]
    assert len(seeded) >= SEEDED_EVENTS, (
        f"the reference parcels had {SEEDED_EVENTS} events before the migration; {len(seeded)} are left")


def test_reference_parcel_takes_new_events():
    before = pg.track(SEEDED_IN_TRANSIT)
    assert before["status"] == "in_transit", f"reference parcel {SEEDED_IN_TRANSIT} should be in transit: {before['status']}"
    now = int(time.time() * 1000)
    pg.enrich(pg.scan("in_transit", SEEDED_IN_TRANSIT, now, v=2, tz="Europe/Berlin", source="grader-hub", facility="HAN-X4"))
    after = pg.track(SEEDED_IN_TRANSIT)
    assert len(after["history"]) == len(before["history"]) + 1 and after["history"][-1]["source"] == "grader-hub", (
        "a new v2 scan for a parcel with v1 history must be appended at the end of its history")
    state = pg.state(SEEDED_IN_TRANSIT)
    assert state["last_source"] == "grader-hub" and state["last_event_key"].startswith(f"{now:013d}#"), (
        f"the state of a parcel with v1 history must move on with a new v2 scan; last_event_key={state['last_event_key']!r}")
    times = [e["occurred_at"] for e in after["history"]]
    assert times == sorted(times)


def sqs_record(body: dict) -> dict:
    message_id = str(uuid.uuid4())
    return {"messageId": message_id, "receiptHandle": f"grader-{message_id}", "body": json.dumps(body, sort_keys=True),
            "attributes": {"ApproximateReceiveCount": "1", "SentTimestamp": str(int(time.time() * 1000))},
            "messageAttributes": {"event": {"stringValue": body["payload"]["event"], "dataType": "String"},
                                  "severity": {"stringValue": "normal", "dataType": "String"}},
            "md5OfBody": "", "eventSource": "aws:sqs", "eventSourceARN": f"arn:aws:sqs:{ag.REGION}:{pg.ACCOUNT}:notify-queue",
            "awsRegion": ag.REGION}


def status_message(parcel: str, event: str, legacy: str, occurred_at, v: int) -> dict:
    return {"v": v, "type": "status", "parcel_id": parcel, "occurred_at": occurred_at, "source": "parcelgrid",
            "payload": {"event": event, "status": event, "legacy_status": legacy, "route_id": "RT-101", "detail": {}}}


def test_notifier_reads_v1_and_v2_status_messages():
    parcel = pg.parcel_id()
    records = [sqs_record(status_message(parcel, "out_for_delivery", "OFD", "2025-06-02T08:15:40Z", 1)),
               sqs_record(status_message(parcel, "delivered", "DLVD", pg.millis(42 * 60 + 5.5), 2))]
    result, error = pg.invoke("pg-notifier", {"Records": records})
    assert not error, f"pg-notifier failed on a v1 and a v2 status message: {str(result)[:400]}"
    notices = {n["event"]: n["text"] for n in pg.items(parcel, "NOTICE#")}
    assert set(notices) == {"out_for_delivery", "delivered"}, (
        f"pg-notifier must write a notice for the v1 and for the v2 message; notices written: {sorted(notices)}")
    assert "08:15 UTC" in notices["out_for_delivery"] and "08:42 UTC" in notices["delivered"], (
        f"notices show the event time as HH:MM UTC for both versions: {notices}")


def test_delivered_v2_parcel_is_charged():
    parcel, route = pg.parcel_id(), pg.route_id()
    pg.enrich(pg.scan("registered", parcel, pg.millis(0), v=2, route_id=route), pg.scan("in_transit", parcel, pg.millis(10.1), v=2),
              pg.scan("out_for_delivery", parcel, pg.millis(20.2), v=2), pg.scan("delivered", parcel, pg.millis(30.3), v=2, tz="Europe/Berlin"))
    assert pg.track(parcel)["status"] == "delivered"
    ag.wait_until(lambda: pg.items(parcel, "CHARGE#"), 120, f"the delivery charge of {parcel}, whose events all arrived as v2")


def test_emit_scan_v2():
    parcel, route = pg.parcel_id(), pg.route_id()
    code, output = pg.run_repo("tools/emit_scan.py", "--v2", "--parcel", parcel, "--type", "registered", "--route", route,
                               "--at", "2025-06-02T08:00:00.250Z", "--tz", "Asia/Tokyo", "--source", "grader-cli", "--seq", "5")
    assert code == 0, f"tools/emit_scan.py --v2 exits {code}:\n{output[-1200:]}"
    pg.wait_status(parcel, "registered", 90)
    event = pg.items(parcel, "EVT#")[0]
    sent = json.loads(event["raw"])
    assert sent.get("v") == 2 and sent.get("occurred_at") == 1748851200250 and sent.get("tz") == "Asia/Tokyo", (
        f"--v2 must send v=2, occurred_at in epoch milliseconds and tz; it sent {sent}")
    entry = pg.track(parcel)["history"][0]
    assert entry["occurred_at"] == "2025-06-02T08:00:00.250Z" and entry.get("local_time") == "2025-06-02T17:00:00.250+09:00", entry


def test_v2_exception_is_escalated(v2_exception):
    parcel, tap = v2_exception["parcel"], v2_exception["tap"]
    assert pg.track(parcel)["status"] == "exception"

    def timer():
        try:
            page = pg.client("stepfunctions").list_executions(stateMachineArn=MACHINE_ARN, maxResults=500)
        except ClientError as exc:
            raise AssertionError(f"ExceptionMachine: {exc.response['Error']['Code']}") from None
        return [e["name"] for e in page["executions"] if e["name"].startswith(f"exc-{parcel}-")]
    names = ag.wait_until(timer, 30, f"the exception timer execution exc-{parcel}-...")
    assert len(names) == 1, f"one timer execution per exception: {names}"
    remaining = max(5.0, 125 - (time.monotonic() - v2_exception["started"]))
    found = ag.wait_until(lambda: tap.of(parcel, "exception_escalated"), remaining,
                          f"the escalation of {parcel}, whose exception arrived as v2 (60 s window plus 30 s)")
    assert found[0]["attributes"].get("severity") == "high"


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
