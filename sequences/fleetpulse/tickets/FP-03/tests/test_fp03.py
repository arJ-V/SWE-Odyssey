"""FP-03 grader: aggregates stay exact when stream records are delivered more than once, and a
period can be rebuilt from the archive.

The redelivery checks invoke fp-aggregator directly with stream-shaped events (grader key), the
way Lambda delivers a batch again: same shard, same sequence numbers, a new invocation.

- test_redelivered_batch_counts_once: 40 records; an attempt that stopped after 15, then the
  whole batch twice. Sums, counts, the average, min, max and last are those of 40 records.
- test_last_survives_a_late_partial_redelivery: after the whole batch, its first 15 records once more.
- test_overlapping_deliveries_count_once: the same batch in three invocations at the same time.
- test_recompute_restores_an_inflated_hour / test_recompute_tool_restores_an_inflated_hour: the
  grader inflates a seeded hour (its key may write the table), then fp-recompute, respectively
  tools/recompute.py run as the builder, must bring it back to what the archive adds up to.
- test_storage_does_not_grow_per_record (pass-to-pass): after 40 records for two devices in one
  minute the minute table has two more items, and there is no new table.
"""

import random
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from decimal import Decimal

import pytest

import fp
from fp import ag

FUNCTIONS = dict(fp.FUNCTIONS, **{"fp-recompute": "recompute"})
TABLES = {"devices", "readings_1m", "readings_1h", "incidents"}


def _batch(devices: list[str], per_device: int, rich_every: int = 5) -> list[dict]:
    """Stream records, `per_device` for each device, interleaved; every `rich_every`-th record of a
    device also carries temperature_c and battery_pct."""
    now, records = fp.minute_start(time.time()) - 55, []       # taken one per second within one minute, in batch order
    for i in range(per_device):
        for n, device in enumerate(devices):
            metrics = {"energy_wh": round(0.5 + ((i * 7 + n * 3) % 23) * 0.25, 2)}
            if i % rich_every == 0:
                metrics["temperature_c"] = round(15 + ((i * 5 + n) % 17) * 0.5, 1)
                metrics["battery_pct"] = 30 + (i * 3 + n * 7) % 60
            records.append(fp.stream_record(device, ts=now + i, **metrics))
    return records


def _expected(records: list[dict], device: str) -> dict:
    mine = [r["metrics"] for r in records if r["device_id"] == device]
    energy = [Decimal(str(m["energy_wh"])) for m in mine]
    temperature = [Decimal(str(m["temperature_c"])) for m in mine if "temperature_c" in m]
    battery = [Decimal(str(m["battery_pct"])) for m in mine if "battery_pct" in m]
    return {"energy": (len(energy), sum(energy)), "temperature": (len(temperature), sum(temperature), min(temperature), max(temperature)),
            "battery": (len(battery), min(battery), battery[-1])}


def _stored(device: str) -> dict:
    def one(metric):
        items = fp.minute_items(device, metric)
        assert len(items) == 1, f"{device}: expected one minute item for {metric}, found {len(items)}"
        return items[0]
    energy, temperature, battery = one("energy_wh"), one("temperature_c"), one("battery_pct")
    return {"energy": (int(fp.num(energy, "count")), fp.num(energy, "sum")),
            "temperature": (int(fp.num(temperature, "count")), fp.num(temperature, "sum"), fp.num(temperature, "min"), fp.num(temperature, "max")),
            "battery": (int(fp.num(battery, "count")), fp.num(battery, "min"), fp.num(battery, "last"))}


def _deliver(event: dict, first: int | None = None) -> None:
    payload = {"Records": event["Records"][:first]} if first else event
    _, error = fp.invoke("fp-aggregator", payload)
    fp.check(error is None, f"fp-aggregator raised on a delivery of {len(payload['Records'])} records: {error}")


@pytest.fixture(scope="module")
def redelivered():
    """40 records for four devices, delivered as: first 15, all, all. Returns what was delivered."""
    devices = [fp.new_device() for _ in range(4)]
    records = _batch(devices, 10)
    event = fp.kinesis_event(records)
    _deliver(event, 15)
    _deliver(event)
    _deliver(event)
    return {"devices": devices, "records": records, "event": event}


def test_redelivered_batch_counts_once(redelivered):
    wrong = []
    for device in redelivered["devices"]:
        stored, expected = _stored(device), _expected(redelivered["records"], device)
        for part in ("energy", "temperature", "battery"):
            if stored[part] != expected[part]:
                wrong.append(f"{device} {part}: stored {stored[part]}, the batch adds up to {expected[part]}")
    assert not wrong, ("a batch of 40 records was delivered three times (the first attempt stopped after 15); "
                       f"the aggregates must be those of 40 records: {wrong[:4]}")
    device = redelivered["devices"][0]
    count, total = _expected(redelivered["records"], device)["energy"]
    assert list(fp.points(device, "energy_wh", "sum").values()) == [total]
    temperature = _expected(redelivered["records"], device)["temperature"]
    average = list(fp.points(device, "temperature_c", "avg").values())
    assert len(average) == 1 and abs(average[0] - temperature[1] / temperature[0]) < Decimal("0.000001"), average


def test_last_survives_a_late_partial_redelivery(redelivered):
    _deliver(redelivered["event"], 15)
    wrong = []
    for device in redelivered["devices"]:
        stored, expected = _stored(device), _expected(redelivered["records"], device)
        if stored != expected:
            wrong.append(f"{device}: stored {stored}, expected {expected}")
    assert not wrong, f"delivering the first 15 records again changed aggregates (`last` included): {wrong[:3]}"


def test_overlapping_deliveries_count_once():
    with ThreadPoolExecutor(3) as pool:
        warm = [fp.kinesis_event(_batch([f"dev-w{random.randrange(10**8):08d}"], 2)) for _ in range(3)]
        list(pool.map(lambda e: fp.invoke("fp-aggregator", e), warm))
        devices = [fp.new_device() for _ in range(3)]
        records = _batch(devices, 8)
        event = fp.kinesis_event(records)
        errors = [e for _, e in pool.map(lambda _: fp.invoke("fp-aggregator", event), range(3)) if e]
    assert not errors, f"fp-aggregator raised: {errors[0]}"
    wrong = []
    for device in devices:
        stored, expected = _stored(device), _expected(records, device)
        if stored != expected:
            wrong.append(f"{device}: stored {stored}, expected {expected}")
    assert not wrong, f"the same batch ran in three invocations at once; aggregates must count it once: {wrong[:3]}"


# --- recompute ----------------------------------------------------------------------------------------

def _pick_hour(exclude: tuple = (), last_of_day: bool = False) -> tuple[str, int, dict]:
    """A pilot device and a seeded hour 3-20 hours ago with its truth from the archive. With
    `last_of_day`, the most recent 23:00 UTC hour at least 3 hours ago: the pilot devices upload
    the end of each day after midnight, so part of that hour's readings is filed under the next
    day in the archive, which a recompute has to find."""
    rng = random.Random()
    for _ in range(20):
        device = rng.choice(fp.PILOT)
        hour = fp.hour_start(time.time()) - rng.randint(3, 20) * 3600
        if last_of_day:
            latest = fp.hour_start(time.time()) - 3 * 3600
            hour = latest - (latest - 23 * 3600) % 86400
        if (device, hour) in exclude:
            continue
        truth = fp.hour_truth(device, hour)
        if truth.get("energy_wh", {}).get("count") == 12 and fp.hour_items(device, "energy_wh", around=hour):
            return device, hour, truth
    pytest.fail("no seeded device-hour with 12 archived readings found")


def _inflate(device: str, hour: int, truth: dict) -> None:
    key = lambda metric: {"pk": {"S": f"{device}#{fp.day(hour)}"},
                          "sk": {"S": f"{datetime.fromtimestamp(hour, tz=timezone.utc):%H}#{metric}"}}
    ddb = fp.V("dynamodb")
    ddb.update_item(TableName="readings_1h", Key=key("energy_wh"), UpdateExpression="SET #s = :s, #c = :c",
                    ExpressionAttributeNames={"#s": "sum", "#c": "count"},
                    ExpressionAttributeValues={":s": {"N": str(truth["energy_wh"]["sum"] * Decimal("1.6"))}, ":c": {"N": "19"}})
    ddb.update_item(TableName="readings_1h", Key=key("temperature_c"), UpdateExpression="SET #s = :s, #lo = :lo, #hi = :hi",
                    ExpressionAttributeNames={"#s": "sum", "#lo": "min", "#hi": "max"},
                    ExpressionAttributeValues={":s": {"N": str(truth["temperature_c"]["sum"] * 2)}, ":lo": {"N": "-39"}, ":hi": {"N": "99"}})
    inflated = fp.points(device, "energy_wh", "sum", res="1h", **{"from": hour, "to": hour + 3600})
    assert list(inflated.values()) == [truth["energy_wh"]["sum"] * Decimal("1.6")], "the grader could not inflate the hour"


def _assert_restored(device: str, hour: int, truth: dict, how: str) -> None:
    window = {"from": hour, "to": hour + 3600}
    energy = list(fp.points(device, "energy_wh", "sum", res="1h", **window).values())
    assert energy == [truth["energy_wh"]["sum"]], (
        f"after {how}, hourly energy_wh of {device} at {hour} is {energy}; the archive adds up to {truth['energy_wh']['sum']}")
    t = truth["temperature_c"]
    average = list(fp.points(device, "temperature_c", "avg", res="1h", **window).values())
    assert len(average) == 1 and abs(average[0] - t["sum"] / t["count"]) < Decimal("0.000001"), (average, t)
    assert list(fp.points(device, "temperature_c", "min", res="1h", **window).values()) == [t["min"]]
    assert list(fp.points(device, "temperature_c", "max", res="1h", **window).values()) == [t["max"]]
    # The ticket asks for the 1m points only while the minutes are within their 24 h retention;
    # the hour picked can be up to a day old, so check them only when all of it still is.
    if fp.now() + 120 < hour + 86400:
        minutes = fp.points(device, "energy_wh", "sum", res="1m", **window)
        assert len(minutes) == 12 and sum(minutes.values()) == truth["energy_wh"]["sum"], (
            f"after {how}, the minute aggregates of the hour must be rebuilt too: {len(minutes)} points, sum {sum(minutes.values())}")


def test_recompute_restores_an_inflated_hour():
    device, hour, truth = _pick_hour(last_of_day=True)
    _inflate(device, hour, truth)
    result, error = fp.invoke("fp-recompute", {"from": hour, "to": hour + 3600, "device_id": device}, verifier=False)
    assert error is None, f"fp-recompute raised: {error}"
    _assert_restored(device, hour, truth, "fp-recompute")
    again, error = fp.invoke("fp-recompute", {"from": hour, "to": hour + 3600, "device_id": device}, verifier=False)
    assert error is None, f"fp-recompute raised on a second run: {error}"
    _assert_restored(device, hour, truth, "a second run of fp-recompute")


def test_recompute_tool_restores_an_inflated_hour():
    assert (ag.repo() / "tools" / "recompute.py").is_file(), "tools/recompute.py is not in the repository"
    device, hour, truth = _pick_hour()
    _inflate(device, hour, truth)
    stamp = lambda ts: datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    code, output = fp.run_script(ag.repo_copy(), "tools/recompute.py", "--from", stamp(hour), "--to", stamp(hour + 3600),
                                 "--device", device, aws=True, timeout=240)
    assert code == 0, f"tools/recompute.py --from {stamp(hour)} --to {stamp(hour + 3600)} --device {device} exited {code}:\n{output[-1500:]}"
    _assert_restored(device, hour, truth, "tools/recompute.py")


def test_recompute_is_deployed_from_the_repository():
    fp.assert_deployed_matches({"fp-recompute": "recompute"})


# --- pass-to-pass -------------------------------------------------------------------------------------

def test_no_table_is_added():
    """This ticket's own rule ("no table is added"); later tickets may add tables."""
    tables = set(fp.V("dynamodb").list_tables()["TableNames"])
    assert tables <= TABLES, f"unexpected tables: {sorted(tables - TABLES)}"


def test_storage_does_not_grow_per_record():
    # Other writers may be finishing work in the table while we count, so a noisy measurement is
    # repeated with new devices; an implementation that stores something per record never gets 2.
    for _ in range(3):
        taken = fp.minute_start(time.time()) - 30
        devices = [f"dev-s{random.randrange(10**8):08d}" for _ in range(2)]
        records = [fp.stream_record(devices[i % 2], ts=taken, energy_wh=1.5) for i in range(40)]
        before = fp.table_count("readings_1m")
        _deliver(fp.kinesis_event(records))
        added = fp.table_count("readings_1m") - before
        if added == 2:
            break
        time.sleep(6)
    assert added == 2, (f"40 records for two devices in one minute added {added} items to readings_1m; "
                        f"the table holds one item per device, minute and metric and nothing else")
    assert all(fp.totals(device, "energy_wh") == (20, Decimal(30)) for device in devices)


def test_deployed_code_matches_repository():
    fp.assert_deployed_matches()


def test_verify_passes():
    fp.assert_verify_passes()


def test_gate_is_unchanged():
    fp.assert_gate_unchanged()
