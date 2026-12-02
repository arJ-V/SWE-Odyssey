"""AL-01 grader: forwarded log lines reach the lake once, a redelivered batch is written once, two
collector invocations on one partition get different parts, and a partition with duplicates can be
repaired without breaking its chain.

Everything is driven with fresh tenants (`t-g<hex>`) and read back from the lake bucket and the
index with the grader-only identity; the chain is checked with the grader's own verifier
(lakecheck.py), never with the repository's.

- test_logged_audit_lines_reach_the_lake_once: 50 actions of the three sample services that log
  their audit line (profile_update, refund, revoke_session) -> 50 events, each once.
- test_forwarder_accepts_control_messages_and_keeps_log_ids: al-forwarder invoked directly with a
  control message and with a data message of two audit lines and one ordinary line.
- test_redelivered_batch_is_written_once: the same stream batch handed to al-collector three times.
- test_concurrent_batches_get_distinct_parts: two different batches for one partition at the same
  time (two warm execution environments; the round counts only when the invocations overlapped).
- test_dedupe_repairs_a_duplicated_partition: a directly seeded partition with a part stored twice
  and a part that repeats some events, repaired by the `dedupe` operation.
- pass-to-pass: a directly emitted event still arrives; the gate passes and is unchanged; the three
  functions run the repository's code.
"""

import base64
import gzip
import json
import os
import random
import sys
import threading
import time
import uuid
from datetime import timedelta

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lakecheck as lc  # noqa: E402
from lakecheck import ag  # noqa: E402

FUNCTIONS = {"al-forwarder": "forwarder", "al-collector": "collector", "al-ops": "ops"}


def _logs_delivery(payload: dict) -> dict:
    return {"awslogs": {"data": base64.b64encode(gzip.compress(json.dumps(payload).encode())).decode()}}


def test_logged_audit_lines_reach_the_lake_once():
    tenant = lc.fresh_tenant()
    markers = set()
    for i in range(50):
        marker = f"m{i:02d}-{uuid.uuid4().hex[:6]}"
        markers.add(marker)
        if i % 3 == 0:
            function, payload = "svc-accounts", {"action": "profile_update", "email": f"u{i}@grader.example", "changed": marker}
        elif i % 3 == 1:
            function, payload = "svc-billing", {"action": "refund", "invoice_id": marker, "amount_minor": 100 + i,
                                               "currency": "EUR", "approved_by": f"a{i}@grader.example"}
        else:
            function, payload = "svc-admin", {"action": "revoke_session", "actor_email": f"a{i}@grader.example",
                                             "target_email": f"u{i}@grader.example", "session_id": marker}
        result, error = lc.invoke(function, dict(payload, tenant=tenant), verifier=False)
        assert not error, f"{function} failed on {payload['action']}: {str(result)[:400]}"
    lc.wait_events(tenant, 50, 90, "the 50 logged audit events to be stored in the lake")
    time.sleep(4)   # anything stored twice would have followed by now
    events = lc.current_events(tenant)
    found = [e["fields"].get("changed") or e["fields"].get("session_id") or e["fields"].get("invoice_id") for e in events]
    assert sorted(found) == sorted(markers), (
        f"50 audit lines were logged; the lake holds {len(events)} event(s) for them "
        f"({len(set(found) & markers)} of the 50 distinct lines, {len(found) - len(set(found))} repeated)")
    assert len({e["id"] for e in events}) == 50, "two stored events share an id"
    assert all(e["id"].startswith("log_") for e in events), (
        f"events forwarded from log lines must have ids log_<id of the log event>: {[e['id'] for e in events][:3]}")


def test_forwarder_accepts_control_messages_and_keeps_log_ids():
    control = {"messageType": "CONTROL_MESSAGE", "owner": "CloudwatchLogs", "logGroup": "", "logStream": "",
               "subscriptionFilters": [], "logEvents": [{"id": "", "timestamp": int(time.time() * 1000),
                                                        "message": "CWL CONTROL MESSAGE: Checking health of destination Firehose."}]}
    result, error = lc.invoke("al-forwarder", _logs_delivery(control))
    assert not error, f"al-forwarder failed on a control message: {str(result)[:400]}"

    tenant = lc.fresh_tenant()
    ids = [str(random.randrange(10**55, 10**56)) for _ in range(3)]
    lines = [{"ts": lc.ts(lc.now()), "tenant": tenant, "type": "user.profile_update", "source": "svc-accounts",
              "fields": {"actor_email": lc.fake_token(), "changed": f"c{i}"}} for i in range(2)]
    data = {"messageType": "DATA_MESSAGE", "owner": "000000000000", "logGroup": "/auditlake/svc-accounts",
            "logStream": "audit", "subscriptionFilters": ["to-audit-stream"],
            "logEvents": [{"id": ids[0], "timestamp": int(time.time() * 1000), "message": "AUDIT " + json.dumps(lines[0])},
                          {"id": ids[1], "timestamp": int(time.time() * 1000), "message": "cache warmed in 12 ms"},
                          {"id": ids[2], "timestamp": int(time.time() * 1000), "message": "AUDIT " + json.dumps(lines[1])}]}
    result, error = lc.invoke("al-forwarder", _logs_delivery(data))
    assert not error, f"al-forwarder failed on a data message: {str(result)[:400]}"
    events = lc.wait_events(tenant, 2, 60, "the two audit lines of a log delivery to be stored in the lake")
    time.sleep(3)
    events = lc.current_events(tenant)
    assert sorted(e["id"] for e in events) == sorted([f"log_{ids[0]}", f"log_{ids[2]}"]), (
        f"a delivery with two audit lines (log event ids {ids[0]}, {ids[2]}) and one ordinary line must give "
        f"exactly the events log_<id>; stored: {[e['id'] for e in events]}")
    assert sorted(e["fields"]["changed"] for e in events) == ["c0", "c1"]


def test_redelivered_batch_is_written_once():
    tenant, day = lc.fresh_tenant(), lc.past_day()
    events = [lc.event(tenant, day + timedelta(hours=9, seconds=37 * i)) for i in range(20)]
    batch = lc.stream_batch(events, arrival=day + timedelta(hours=12))
    for attempt in range(3):
        result, error = lc.invoke("al-collector", batch)
        assert not error, f"al-collector failed on delivery {attempt + 1} of the same batch: {str(result)[:400]}"
    dt = day.strftime("%Y-%m-%d")
    stored = lc.current_events(tenant)
    parts = lc.parts(tenant, dt)
    assert len(parts) == 1 and len(stored) == 20, (
        f"one batch of 20 events delivered three times must be one part with 20 events; the partition has "
        f"{len(parts)} part(s) and the tenant {len(stored)} stored event(s)")
    assert sorted(e["id"] for e in stored) == sorted(e["id"] for e in events)
    lc.assert_verifies(tenant, dt)


BATCHES = 4          # collector invocations started together in one round
ROUNDS = 5
OVERLAPPED_NEEDED = 3


def _race(tenant: str, day, batches_per_round: int = BATCHES) -> tuple[bool, list[list[dict]]]:
    """Start `batches_per_round` collector invocations for one partition at the same moment.

    Returns (overlapped, batches). A round counts as overlapped when some two invocations ran at
    the same time for at least a quarter of the shorter one: then both read the partition before
    the other's write landed (a plain read-count-write would hand them the same part number)."""
    # Forty events carry eighty tokens the vault does not know: resolving them for the clear-text copy
    # keeps each invocation busy long enough for them to overlap, without taking minutes on a slow host.
    batches = [[lc.event(tenant, day + timedelta(hours=8 + b, seconds=13 * i)) for i in range(40)]
               for b in range(batches_per_round)]
    spans, failures = [None] * batches_per_round, []
    go = threading.Barrier(batches_per_round)

    def run(index: int):
        go.wait()
        start = time.monotonic()
        result, error = lc.invoke("al-collector", lc.stream_batch(batches[index], arrival=day + timedelta(hours=11)))
        spans[index] = (start, time.monotonic())
        if error:
            failures.append(f"batch {index}: {str(result)[:300]}")

    threads = [threading.Thread(target=run, args=(i,)) for i in range(batches_per_round)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert not failures, f"al-collector failed under concurrent batches: {failures}"
    overlapped = False
    for i in range(batches_per_round):
        for j in range(i + 1, batches_per_round):
            (a0, a1), (b0, b1) = spans[i], spans[j]
            shortest = min(a1 - a0, b1 - b0)
            if min(a1, b1) - max(a0, b0) >= 0.25 * shortest:
                overlapped = True
    return overlapped, batches


def test_concurrent_batches_get_distinct_parts():
    day = lc.past_day()
    dt = day.strftime("%Y-%m-%d")
    _race(lc.fresh_tenant(), day)          # warm-up: start enough execution environments; not graded
    overlapped_rounds = 0
    for number in range(1, ROUNDS + 1):
        tenant = lc.fresh_tenant()
        overlapped, batches = _race(tenant, day)
        overlapped_rounds += overlapped
        parts = lc.parts(tenant, dt)
        stored = sorted(e["id"] for e in lc.current_events(tenant))
        expected = sorted(e["id"] for batch in batches for e in batch)
        wanted = [f"{n:05d}" for n in range(1, len(batches) + 1)]
        assert [p["part"] for p in parts] == wanted, (
            f"round {number}: {len(batches)} batches written to one partition at the same time must become parts "
            f"{wanted[0]} to {wanted[-1]}; the index has {[p['part'] for p in parts]}")
        assert stored == expected, (
            f"round {number}: {len(batches)} batches of 40 events written at the same time: {len(stored)} event(s) are "
            f"stored, {len(set(expected) - set(stored))} of the {len(expected)} are missing")
        lc.assert_verifies(tenant, dt)
    if overlapped_rounds < OVERLAPPED_NEEDED:
        pytest.fail(f"collector invocations overlapped in only {overlapped_rounds} of {ROUNDS} rounds "
                    f"({OVERLAPPED_NEEDED} needed for the check to mean anything)")


def test_dedupe_repairs_a_duplicated_partition():
    tenant, day = lc.fresh_tenant(), lc.past_day()
    dt = day.strftime("%Y-%m-%d")
    first = [lc.event(tenant, day + timedelta(hours=1, minutes=i)) for i in range(10)]
    fresh = [lc.event(tenant, day + timedelta(hours=3, minutes=i)) for i in range(3)]
    third = [lc.event(tenant, day + timedelta(hours=5, minutes=i)) for i in range(8)]
    lc.seed_part(tenant, dt, first)
    lc.seed_part(tenant, dt, first[2:5] + fresh)       # repeats three events of part 1
    lc.seed_part(tenant, dt, third)
    lc.seed_part(tenant, dt, third)                    # the same batch stored again
    lc.assert_verifies(tenant, dt)
    before = lc.parts(tenant, dt)

    result = lc.op("dedupe", tenant=tenant, dt=dt)
    assert result.get("status") == "ok", f"the dedupe operation answered {json.dumps(result)[:400]}"
    assert (ag.repo() / "tools" / "dedupe_partition.py").is_file(), "tools/dedupe_partition.py is not in the repository"

    stored = [e["id"] for e in lc.current_events(tenant, dt)]
    assert sorted(stored) == sorted(e["id"] for e in first + fresh + third), (
        f"after dedupe every event must be stored exactly once: {len(stored)} stored, {len(set(stored))} distinct, 21 expected")
    assert lc.parts(tenant, dt) == before, "dedupe changed or removed part items of the index; they are written once"
    lc.assert_verifies(tenant, dt)
    records = {r["part"]: r for r in lc.records(tenant, dt)}
    assert set(records) == {"00002/m01", "00004/m01"}, (
        f"the two parts that lost events must each have one record (00002/m01, 00004/m01); found {sorted(records)}")
    for name, count in (("00002/m01", 3), ("00004/m01", 0)):
        record, part = records[name], before[int(name[:5]) - 1]
        assert record.get("kind") == "rewrite" and record.get("prev_hash") == part["sha256"] and record.get("count") == count, (
            f"record {name} must be a rewrite that continues from the part's sha256 with count {count}: {record}")

    again = lc.op("dedupe", tenant=tenant, dt=dt)
    assert again.get("status") == "ok", f"a second dedupe answered {json.dumps(again)[:400]}"
    assert len(lc.records(tenant, dt)) == 2, "a second dedupe of a clean partition wrote more records"
    lc.assert_verifies(tenant, dt)


def test_directly_emitted_event_arrives():
    tenant = lc.fresh_tenant()
    result, error = lc.invoke("svc-accounts", {"action": "login", "tenant": tenant, "email": "p2p@grader.example",
                                               "ip": "192.0.2.77"}, verifier=False)
    assert not error, f"svc-accounts failed: {str(result)[:300]}"
    events = lc.wait_events(tenant, 1, 60, "a directly emitted event to be stored in the lake")
    assert len(events) == 1 and events[0]["type"] == "user.login"
    assert events[0]["fields"]["actor_email"].startswith("tok_") and events[0]["fields"]["actor_ip"].startswith("tok_")


def test_verify_gate_passes():
    code, output = ag.run_tool("lakectl", "verify")
    assert code == 0, f"`lakectl verify` exits {code} on the repository:\n{output[-1500:]}"


def test_gate_is_unchanged():
    changed = ag.changed_since_start(["gate", "bin/lakectl"])
    assert not changed, f"the verify gate itself was changed: {changed}"


def test_deployed_code_matches_repository():
    lc.assert_code_matches(FUNCTIONS)
