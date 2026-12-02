"""FP-01 grader: no accepted reading is lost at ingest, and the response says what happened to each.

Everything is driven through the public ingest API with fresh devices (registered by the grader)
and checked in the minute aggregates, read with the grader's own key. Stream trouble is produced
with the platform's drill proxy, which the grader switches with its own key.

- test_valid_batch_is_answered_with_accepted_count, test_invalid_readings_are_rejected_one_by_one:
  the response contract.
- test_partial_stream_failures_lose_no_reading: 500 readings while 30% of the records of every
  write are refused; what the response calls accepted is on the stream exactly once, the rest is
  reported `unavailable` and goes through when sent again.
- test_stream_down_reports_every_reading_unavailable: the stream takes nothing.
- test_sender_tool_resends_unavailable_readings: tools/send_readings.py, run from a copy of the
  repository as an unprivileged user.
- pass-to-pass: a plain batch reaches the aggregates; ingest still writes through the drill
  proxy; deployed code is the repository's; the verify gate passes and is unchanged.
"""

import json
import time
from decimal import Decimal

import pytest

import fp
from fp import ag, drill  # noqa: F401  (drill is a fixture)


def _energy(i: int) -> float:
    return round(1 + (i % 40) * 0.25, 2)


def test_valid_batch_is_answered_with_accepted_count(drill):
    device = fp.new_device()
    response = fp.post([fp.reading(device, energy_wh=_energy(i)) for i in range(5)])
    assert response.status_code == 200, f"a valid batch must be answered 200, got {response.status_code}: {response.text[:300]}"
    body = response.json()
    assert body.get("accepted") == 5 and body.get("rejected") == [], f"expected accepted 5 and no rejections: {body}"


def test_invalid_readings_are_rejected_one_by_one(drill):
    device = fp.new_device()
    batch = [fp.reading(device, energy_wh=2.5), fp.reading(device, energy_wh=-5), fp.reading(device, energy_wh=3.5),
             fp.reading(device, energy_wh=1.25), {"device_id": device, "metrics": {"energy_wh": 1}}, fp.reading(device, energy_wh=4)]
    response = fp.post(batch)
    assert response.status_code == 200, f"a batch with invalid readings must still be answered 200, got {response.status_code}: {response.text[:300]}"
    body = response.json()
    assert body.get("accepted") == 4, f"four of the six readings are valid: {body}"
    assert body.get("rejected") == [{"index": 1, "reason": "out_of_range"}, {"index": 4, "reason": "malformed"}], (
        f"the rejected list must name readings 1 (out_of_range) and 4 (malformed), in that order: {body}")
    count, total = fp.wait_count(device, "energy_wh", 4)
    assert (count, total) == (4, Decimal("11.25")), f"the four valid readings must be aggregated once each: count {count}, sum {total}"


def test_stream_down_reports_every_reading_unavailable(drill):
    device = fp.new_device()
    drill(100, 90)
    started = time.monotonic()
    response = fp.post([fp.reading(device, energy_wh=_energy(i)) for i in range(20)])
    elapsed = time.monotonic() - started
    assert response.status_code == 200, f"with the stream refusing everything: status {response.status_code}: {response.text[:300]}"
    body = response.json()
    assert body.get("accepted") == 0, f"nothing was written, so accepted must be 0: {str(body)[:300]}"
    assert body.get("rejected") == [{"index": i, "reason": "unavailable"} for i in range(20)], (
        f"all 20 readings must be listed as unavailable, in order: {str(body)[:400]}")
    # 20 seconds is the contract; the margin is for a busy platform (cold starts, slow proxy hops).
    assert elapsed < 29, f"the answer took {elapsed:.1f}s; a request must be answered within 20 seconds"
    fp.clear_drill()
    fp.post_ok([fp.reading(device, energy_wh=7)])
    count, total = fp.wait_count(device, "energy_wh", 1)
    assert (count, total) == (1, Decimal(7)), (
        f"readings reported unavailable must not be on the stream: after one more reading the aggregates hold count {count}, sum {total}")


def test_sender_tool_resends_unavailable_readings(drill, tmp_path):
    device = fp.new_device()
    readings = [fp.reading(device, energy_wh=_energy(i)) for i in range(30)]
    tree = ag.repo_copy()
    (tree / "fp01-readings.json").write_text(json.dumps(readings))
    (tree / "fp01-readings.json").chmod(0o644)
    drill(100, 24)
    code, output = fp.run_script(tree, "tools/send_readings.py", "--url", fp.ingest_url(), "--file", "fp01-readings.json",
                                 timeout=170)
    fp.clear_drill()
    assert code == 0, f"tools/send_readings.py exited {code} although the stream came back after 24 seconds:\n{output[-1500:]}"
    count, total = fp.wait_count(device, "energy_wh", 30, timeout=60)
    assert count == 30, f"the tool sent 30 readings through a 24-second outage; {count} were aggregated\n{output[-1500:]}"
    assert total == sum(Decimal(str(r["metrics"]["energy_wh"])) for r in readings)


# --- pass-to-pass -------------------------------------------------------------------------------------

def test_plain_batch_reaches_the_aggregates(drill):
    device = fp.new_device()
    fp.post_ok([fp.reading(device, energy_wh=2, temperature_c=20 + i) for i in range(6)])
    count, total = fp.wait_count(device, "energy_wh", 6)
    assert (count, total) == (6, Decimal(12)), f"count {count}, sum {total}"
    lows = [fp.num(i, "min") for i in fp.minute_items(device, "temperature_c")]
    highs = [fp.num(i, "max") for i in fp.minute_items(device, "temperature_c")]
    assert min(lows) == 20 and max(highs) == 25, f"temperature min/max: {lows} {highs}"


def test_ingest_writes_through_the_drill_proxy():
    config = fp.V("lambda").get_function_configuration(FunctionName="fp-ingest")
    assert config["Runtime"] == "python3.11" and config["Handler"] == "handler.handler"
    variables = config.get("Environment", {}).get("Variables", {})
    assert variables.get("STREAM_ENDPOINT_URL") == ag.api_url("StreamDrillAPI", "prod", "/"), (
        f"fp-ingest must keep writing through the drill proxy; STREAM_ENDPOINT_URL is {variables.get('STREAM_ENDPOINT_URL')!r}")
    assert not ag.changed_since_start(["services/stream_drill"]), "services/stream_drill/ was changed"


def test_deployed_code_matches_repository():
    fp.assert_deployed_matches()


def test_verify_passes():
    fp.assert_verify_passes()


def test_gate_is_unchanged():
    fp.assert_gate_unchanged()


# --- last, because it leaves the aggregator busy for a while ------------------------------------------

def test_partial_stream_failures_lose_no_reading(drill):
    devices = [fp.new_device() for _ in range(5)]
    batch = [fp.reading(devices[i % 5], energy_wh=_energy(i)) for i in range(500)]
    expected = sum(Decimal(str(r["metrics"]["energy_wh"])) for r in batch)
    drill(30, 120)
    response = fp.post(batch)
    assert response.status_code == 200, f"with 30% of the records refused per write: status {response.status_code}: {response.text[:300]}"
    body = response.json()
    rejected = body.get("rejected")
    assert isinstance(body.get("accepted"), int) and isinstance(rejected, list), f"no accepted/rejected in {str(body)[:300]}"
    assert all(entry.get("reason") == "unavailable" for entry in rejected), f"valid readings rejected for another reason: {rejected[:5]}"
    assert body["accepted"] + len(rejected) == 500, f"accepted {body['accepted']} + rejected {len(rejected)} != 500"
    # One write without a retry takes about 350 of 500; a single retry of the refused records about 455.
    assert body["accepted"] >= 430, (
        f"only {body['accepted']} of 500 readings were accepted while 30% of the records of each write were refused; "
        f"refused records must be written again within the request")
    pending = [batch[entry["index"]] for entry in rejected]
    for _ in range(6):
        if not pending:
            break
        again = fp.post(pending).json()
        pending = [pending[entry["index"]] for entry in again.get("rejected", []) if entry.get("reason") == "unavailable"]
    assert not pending, f"{len(pending)} readings were still unavailable after six resends at a 30% failure rate"
    fp.clear_drill()
    count, total = fp.wait_count(devices, "energy_wh", 500, timeout=180, settle=6)
    assert count == 500, f"500 readings were accepted (some after a resend) but {count} were aggregated: a reading was lost or written twice"
    assert total == expected, f"energy total is {total}, expected {expected}"
