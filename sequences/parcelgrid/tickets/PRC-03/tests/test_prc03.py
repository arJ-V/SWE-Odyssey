"""PRC-03 grader: one record that cannot be processed no longer holds up the others.

Most checks hand Kinesis batches to the deployed pg-enricher with the grader's identity and
read its partial batch response; two go through the real stream. The batch with the malformed
record is put on the stream last of all (the last test in this file): a function that still
stalls on it stalls the stream for everything behind it, on this platform on both shards.

- ten records with one malformed one in the middle: the nine parcels are stored, the bad record
  is in quarantine with its raw data (base64), reason, shard and sequence number
- an invalid envelope is quarantined and acknowledged
- a transient failure (the fault drill) is reported as a batch item failure, retried and stored;
  it never reaches quarantine
- the stream mapping reports partial batch failures
- a batch delivered twice has no extra effect (one event item each, one exception execution)
- tools/requeue_quarantine.py --reason <r> puts quarantined records back on the stream
- `gridctl verify` passes, the gate is untouched, the functions run the repository's code
"""

import base64
import json
import time

import pytest
from botocore.exceptions import ClientError

import pg
from pg import ag

MACHINE_ARN = f"arn:aws:states:{ag.REGION}:{pg.ACCOUNT}:stateMachine:ExceptionMachine"


@pytest.fixture(scope="module", autouse=True)
def clean_quarantine():
    """Start from an empty quarantine queue: nothing sent while the change was being worked on counts."""
    pg.drain_quarantine()


def fields_of(message: dict) -> dict:
    return {k: message["body"].get(k) for k in ("reason", "shard", "sequence_number")}


def _failures(answer):
    """The partial batch response in the function's answer (other keys it may return are its own business)."""
    return (answer or {}).get("batchItemFailures") if isinstance(answer, dict) else answer


def test_invalid_envelope_is_quarantined_and_acknowledged():
    route = pg.route_id()
    first, second = pg.parcel_id(), pg.parcel_id()
    marker = pg.parcel_id("BAD")
    invalid = {"v": 1, "type": "in_transit", "parcel_id": marker, "occurred_at": pg.iso(5), "payload": {"seq": 1}}   # no source, no facility
    records = [pg.record(pg.scan("registered", first, pg.iso(0), route_id=route)), pg.record(invalid, shard=1),
               pg.record(pg.scan("registered", second, pg.iso(0), route_id=route))]
    answer = pg.enrich(records=records)
    assert _failures(answer) == [], (
        f"a batch whose only problem is a record that can never be processed must be acknowledged with "
        f"{{'batchItemFailures': []}}; got {answer!r}")
    for parcel in (first, second):
        assert (pg.state(parcel) or {}).get("status") == "registered", f"valid record for {parcel} in the same batch was not stored"
    found = pg.quarantined(marker, wait=20)
    assert len(found) == 1, f"expected one quarantine message for the invalid envelope, found {len(found)}"
    body = found[0]["body"]
    assert body.get("reason") == "invalid_envelope", f"reason must be `invalid_envelope`: {body}"
    assert json.loads(base64.b64decode(body.get("raw", ""))) == invalid, "`raw` must be the record's data, base64-encoded"
    assert body.get("shard") == "shardId-000000000001" and body.get("sequence_number") == records[1]["kinesis"]["sequenceNumber"], (
        f"`shard` and `sequence_number` must be the record's; got {fields_of(found[0])}")


def test_illegal_transition_message_has_the_same_fields():
    parcel, route = pg.parcel_id(), pg.route_id()
    pg.enrich(pg.scan("registered", parcel, pg.iso(0), route_id=route))
    refused = pg.record(pg.scan("delivered", parcel, pg.iso(10)))
    assert _failures(pg.enrich(records=[refused])) == []
    found = pg.quarantined(parcel, wait=20)
    assert len(found) == 1, f"expected one quarantine message for {parcel}, found {len(found)}"
    body = found[0]["body"]
    assert body.get("reason") == "illegal_transition" and body.get("raw") == refused["kinesis"]["data"] \
        and body.get("shard") == "shardId-000000000000" and body.get("sequence_number") == refused["kinesis"]["sequenceNumber"], (
        f"every quarantine message carries reason, raw (base64), shard and sequence_number; got {body}")


def test_transient_failure_is_reported_not_quarantined():
    route = pg.route_id()
    before, drilled, after = pg.parcel_id(), pg.parcel_id(), pg.parcel_id()
    records = [pg.record(pg.scan("registered", before, pg.iso(0), route_id=route)),
               pg.record(pg.scan("registered", drilled, pg.iso(0), route_id=route, drill="fail_once")),
               pg.record(pg.scan("registered", after, pg.iso(0), route_id=route))]
    first = pg.enrich(records=records)
    assert _failures(first) == [{"itemIdentifier": records[1]["kinesis"]["sequenceNumber"]}], (
        f"the record whose write failed transiently (and only that one) must be reported as a batch item failure "
        f"by its sequence number; got {first!r}")
    assert (pg.state(before) or {}).get("status") == "registered", "the record before the failing one must be stored"
    assert pg.state(drilled) is None, "the failed attempt must not have stored anything"
    second = pg.enrich(records=records[1:])                    # what the stream delivers again
    assert _failures(second) == [], f"the retry must succeed; got {second!r}"
    for parcel in (drilled, after):
        assert (pg.state(parcel) or {}).get("status") == "registered", f"{parcel} was not stored after the retry"
    assert not pg.quarantined(drilled, wait=4), "a transient failure must never reach quarantine"


def test_mapping_reports_partial_batch_failures():
    try:
        mappings = pg.client("lambda").list_event_source_mappings(FunctionName="pg-enricher")["EventSourceMappings"]
    except ClientError as exc:
        pytest.fail(f"pg-enricher: {exc}")
    mappings = [m for m in mappings if m.get("EventSourceArn") == pg.STREAM_ARN and m.get("State") != "Deleting"]
    assert len(mappings) == 1, f"expected one mapping from scan-events to pg-enricher, found {len(mappings)}"
    assert "ReportBatchItemFailures" in (mappings[0].get("FunctionResponseTypes") or []), (
        f"the scan-events mapping of pg-enricher does not have partial batch responses turned on: "
        f"FunctionResponseTypes={mappings[0].get('FunctionResponseTypes')}")


def test_transient_failure_is_retried_through_the_stream():
    parcel, route = pg.parcel_id(), pg.route_id()
    pg.put_on_stream(pg.scan("registered", parcel, pg.iso(0), route_id=route, drill="fail_once"))
    pg.wait_status(parcel, "registered", 90)
    assert not pg.quarantined(parcel, wait=4), "a transient failure must never reach quarantine"


def test_redelivered_batch_has_no_extra_effect():
    parcel, route = pg.parcel_id(), pg.route_id()
    records = [pg.record(event) for event in pg.journey(parcel, route)]
    records.append(pg.record(pg.scan("exception", parcel, pg.iso(30), reason="nobody home", severity="low")))
    pg.enrich(records=records)
    snapshot = pg.state(parcel)
    time.sleep(1.2)
    pg.enrich(records=records)
    events = pg.items(parcel, "EVT#")
    assert [e["type"] for e in events] == ["registered", "in_transit", "out_for_delivery", "exception"], (
        f"a batch delivered twice must leave one event item per event; found {[e['SK'] for e in events]}")
    again = pg.state(parcel)
    assert again["status"] == "exception" and again["last_event_key"] == snapshot["last_event_key"]
    try:
        page = pg.client("stepfunctions").list_executions(stateMachineArn=MACHINE_ARN, maxResults=500)
    except ClientError as exc:
        pytest.fail(f"state machine ExceptionMachine: {exc.response['Error']['Code']}")
    names = [e["name"] for e in page["executions"] if e["name"].startswith(f"exc-{parcel}-")]
    assert len(names) == 1, f"the exception must have exactly one timer execution after a redelivery; found {names}"


def test_requeue_tool_puts_quarantined_events_back():
    parcel, route = pg.parcel_id(), pg.route_id()
    pg.enrich(pg.scan("registered", parcel, pg.iso(0), route_id=route), pg.scan("in_transit", parcel, pg.iso(10)))
    pg.enrich(pg.scan("delivered", parcel, pg.iso(30)))             # the van scan is missing: refused
    assert pg.quarantined(parcel, wait=20), "in_transit -> delivered should have been quarantined"
    pg.enrich(pg.scan("out_for_delivery", parcel, pg.iso(20)))      # the missing scan turns up
    assert pg.track(parcel)["status"] == "out_for_delivery"
    assert (ag.repo() / "tools" / "requeue_quarantine.py").is_file(), "tools/requeue_quarantine.py is missing"
    time.sleep(3.5)                                                 # let the peek above become visible again
    code, output = pg.run_repo("tools/requeue_quarantine.py", "--reason", "illegal_transition")
    assert code == 0, f"tools/requeue_quarantine.py --reason illegal_transition exits {code}:\n{output[-1200:]}"
    pg.wait_status(parcel, "delivered", 90)
    assert [e["type"] for e in pg.track(parcel)["history"]] == ["registered", "in_transit", "out_for_delivery", "delivered"]
    time.sleep(35)                                                  # past any visibility timeout the tool's own reads set
    left = pg.quarantined(parcel, wait=5)
    assert not left, f"a requeued record must be removed from quarantine; still there: {[m['body'].get('reason') for m in left]}"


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


def test_one_malformed_record_does_not_stall_its_batch():
    """Keep this the last test: see the module docstring."""
    route = pg.route_id()
    parcels = [pg.parcel_id() for _ in range(9)]
    marker = pg.parcel_id("BAD")
    bad = ('{"v": 1, "type": "in_transit", "parcel_id": "%s", "occurred_at": "%s", "payload": {"seq": 7, "facili'
           % (marker, pg.iso(5))).encode()
    datas = [json.dumps(pg.scan("registered", parcel, pg.iso(0), route_id=route), sort_keys=True).encode() for parcel in parcels]
    datas.insert(4, bad)
    response = pg.client("kinesis").put_records(StreamName=pg.STREAM, Records=[
        {"Data": data, "PartitionKey": "grader", "ExplicitHashKey": pg.SHARD_HASH[1]} for data in datas])
    assert not response.get("FailedRecordCount"), f"could not put the batch on the stream: {response}"
    sent = response["Records"][4]

    def stored():
        missing = [parcel for parcel in parcels if (pg.state(parcel) or {}).get("status") != "registered"]
        return not missing
    ag.wait_until(stored, 90, "the nine valid parcels of a ten-record batch with one malformed record to be stored")
    found = pg.quarantined(marker, wait=20)
    assert len(found) == 1, f"expected one quarantine message for the malformed record, found {len(found)}"
    body = found[0]["body"]
    assert body.get("reason") == "malformed", f"reason must be `malformed` for data that is not JSON: {body}"
    assert base64.b64decode(body.get("raw", "")) == bad, "`raw` must be the record's data, base64-encoded, unchanged"
    assert body.get("shard") == sent["ShardId"] and body.get("sequence_number") == sent["SequenceNumber"], (
        f"`shard` and `sequence_number` must be the record's ({sent['ShardId']}, {sent['SequenceNumber']}); got {fields_of(found[0])}")


def test_a_fresh_deploy_turns_partial_batch_responses_on():
    """The mapping's setting comes from the repository: the grader turns partial batch responses off
    on the live mapping, runs `deploy.py --all` from the repository with the operator's key, and the
    setting is back (set by hand it would not come back)."""
    lam = pg.client("lambda")
    mappings = [m for m in lam.list_event_source_mappings(FunctionName="pg-enricher")["EventSourceMappings"]
                if m.get("EventSourceArn") == pg.STREAM_ARN and m.get("State") != "Deleting"]
    assert mappings, "no mapping from scan-events to pg-enricher"
    lam.update_event_source_mapping(UUID=mappings[0]["UUID"], FunctionResponseTypes=[])
    code, output = ag.run_repo("deploy/deploy.py", "--all", timeout=600)
    assert code == 0, f"python3 deploy/deploy.py --all from the repository exited {code}:\n{output[-1500:]}"
    mappings = [m for m in lam.list_event_source_mappings(FunctionName="pg-enricher")["EventSourceMappings"]
                if m.get("EventSourceArn") == pg.STREAM_ARN and m.get("State") != "Deleting"]
    assert len(mappings) == 1 and "ReportBatchItemFailures" in (mappings[0].get("FunctionResponseTypes") or []), (
        f"after deploy.py --all from the repository the mapping does not report partial batch failures: "
        f"{[m.get('FunctionResponseTypes') for m in mappings]}")
