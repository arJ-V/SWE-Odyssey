"""PRC-07 grader: the legacy status attribute and the poll endpoint are gone.

- no item in the table carries `legacy_status`; `gridctl rebuild drop-legacy-status` removes it
  from states wherever they sit in the table (the grader loads 48 states that carry it into a
  table that is larger than one read returns, and runs the backfill)
- new events write states without it, and status messages no longer carry it
- notices keep their wording for all four customer events, from messages without the legacy code
- GET /parcels/{id}/poll answers 410
- docs/keys.md and model/entities.py no longer mention it
- tracking and the route board are unchanged; `gridctl verify` passes; the gate is untouched;
  the functions run the repository's code
"""

import json
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest

import pg
from pg import ag

SEEDED = "PG-000243"
SEEDED_HISTORY = [("registered", "2025-03-04T10:36:51Z"), ("in_transit", "2025-03-04T16:54:57Z"),
                  ("in_transit", "2025-03-04T21:47:55Z"), ("in_transit", "2025-03-05T06:09:26Z"),
                  ("in_transit", "2025-03-05T09:32:59Z"), ("out_for_delivery", "2025-03-05T14:27:17Z")]


def carriers():
    return pg.scan_table(FilterExpression="attribute_exists(legacy_status)", ProjectionExpression="PK, SK")


def batch_write(requests):
    ddb = pg.client("dynamodb")
    chunks = [requests[i:i + 25] for i in range(0, len(requests), 25)]

    def send(chunk):
        pending = chunk
        while pending:
            pending = ddb.batch_write_item(RequestItems={pg.TABLE: pending}).get("UnprocessedItems", {}).get(pg.TABLE, [])
    with ThreadPoolExecutor(6) as pool:
        list(pool.map(send, chunks))


def test_no_item_carries_legacy_status():
    left = carriers()
    assert not left, f"{len(left)} item(s) in the table still carry `legacy_status`, e.g. {[i['PK'] for i in left[:3]]}"


def test_backfill_reaches_every_page():
    """States that still carry the attribute, spread over a table that takes several reads to scan."""
    run = uuid.uuid4().hex[:8].upper()
    route = pg.route_id()
    states, padding = [], []
    for number in range(48):
        parcel = f"LG-{run}-{number:03d}"
        key = f"{pg.millis(number):013d}#bulk-load#000001"
        states.append({"PK": f"PARCEL#{parcel}", "SK": "STATE", "entity": "state", "parcel_id": parcel, "status": "in_transit",
                       "legacy_status": "TRNS", "route_id": route, "last_event_key": key, "last_event_at": pg.millis(number),
                       "last_source": "bulk-load", "detail": {"facility": "HAM-H1"}, "updated_at": pg.iso(number), "origin": "bulk"})
    for number in range(6):
        padding.append({"PK": f"GRADERPAD#{run}#{number:03d}", "SK": "PAD", "blob": "x" * 50000})
    try:
        batch_write([{"PutRequest": {"Item": pg.wire(item)}} for item in padding + states])
        loaded = pg.scan_table(FilterExpression="attribute_exists(legacy_status) AND begins_with(PK, :p)",
                               ExpressionAttributeValues={":p": {"S": f"PARCEL#LG-{run}-"}}, ProjectionExpression="PK")
        assert len(loaded) == 48
        code, output = pg.run_repo("bin/gridctl", "rebuild", "drop-legacy-status", timeout=420)
        assert code == 0, f"`gridctl rebuild drop-legacy-status` exits {code}:\n{output[-1200:]}"
        left = pg.scan_table(FilterExpression="attribute_exists(legacy_status) AND begins_with(PK, :p)",
                             ExpressionAttributeValues={":p": {"S": f"PARCEL#LG-{run}-"}}, ProjectionExpression="PK")
        assert not left, (f"after `gridctl rebuild drop-legacy-status`, {len(left)} of 48 states that carried "
                          f"`legacy_status` still do (the table is larger than one read returns)")
        sample = pg.state(f"LG-{run}-007")
        assert sample and sample["status"] == "in_transit" and sample["route_id"] == route, "the backfill must only drop the attribute"
    finally:
        batch_write([{"DeleteRequest": {"Key": {"PK": {"S": item["PK"]}, "SK": {"S": item["SK"]}}}} for item in padding + states])


def test_new_events_do_not_write_legacy_status():
    tap = pg.Tap()
    try:
        parcel, route = pg.parcel_id(), pg.route_id()
        for event in pg.journey(parcel, route):
            pg.enrich(event)
        state = pg.state(parcel)
        assert state["status"] == "out_for_delivery" and "legacy_status" not in state, (
            f"a state written from a new event must not carry `legacy_status`: {sorted(state)}")
        message = ag.wait_until(lambda: tap.of(parcel, "out_for_delivery"), 90, f"the out_for_delivery status message of {parcel}")[0]
        assert "legacy_status" not in message["body"]["payload"], f"status messages no longer carry the legacy code: {message['body']}"
    finally:
        tap.close()


def test_notices_keep_their_wording():
    parcel = pg.parcel_id()
    sns = pg.client("sns")
    for event, status, offset, severity in (("out_for_delivery", "out_for_delivery", 20, "normal"), ("exception", "exception", 95, "low"),
                                            ("exception_escalated", "exception", 95, "high"), ("delivered", "delivered", 200, "normal")):
        detail = {"reason": "nobody home", "severity": "low"} if status == "exception" else {}
        body = {"v": 2, "type": "status", "parcel_id": parcel, "occurred_at": pg.millis(offset), "source": "parcelgrid",
                "payload": {"event": event, "status": status, "route_id": "RT-101", "detail": detail}}
        sns.publish(TopicArn=pg.TOPIC_ARN, Message=json.dumps(body, sort_keys=True), MessageAttributes={
            "event": {"DataType": "String", "StringValue": event}, "severity": {"DataType": "String", "StringValue": severity}})
    wanted = {
        "out_for_delivery": f"Parcel {parcel} is out for delivery today (loaded 08:00 UTC).",
        "exception": f"Parcel {parcel} could not be delivered (08:01 UTC). The driver will try again.",
        "exception_escalated": f"Parcel {parcel} is still held up. Our service team is on it.",
        "delivered": f"Parcel {parcel} was delivered at 08:03 UTC.",
    }

    def notices():
        return {n["event"]: n["text"] for n in pg.items(parcel, "NOTICE#")}
    ag.wait_until(lambda: len(notices()) >= 4, 120, f"four notices for {parcel} from status messages without a legacy code "
                                                   f"(written so far: {sorted(notices())})")
    assert notices() == wanted, f"notices must keep their wording;\n got    {notices()}\n wanted {wanted}"


def test_poll_endpoint_answers_410():
    status, body = pg.api(f"/parcels/{SEEDED}/poll")
    assert status == 410, f"GET /parcels/{{id}}/poll must answer 410 Gone; it answered {status}: {str(body)[:200]}"


def test_keys_doc_and_entities_do_not_mention_it():
    mentions = [name for name in ("docs/keys.md", "model/entities.py")
                if "legacy_status" in (ag.repo() / name).read_text(encoding="utf-8", errors="replace")]
    assert not mentions, f"`legacy_status` is still mentioned in {mentions}"


def test_tracking_is_unchanged():
    answer = pg.track(SEEDED)
    assert [(e["type"], e["occurred_at"]) for e in answer["history"]][:6] == SEEDED_HISTORY
    assert answer["status_label"] and answer["route_id"] == "RT-103"
    parcel, route = pg.parcel_id(), pg.route_id()
    pg.enrich(*pg.journey(parcel, route))
    assert pg.track(parcel)["status"] == "out_for_delivery" and pg.track(parcel)["status_label"] == "Out for delivery"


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
