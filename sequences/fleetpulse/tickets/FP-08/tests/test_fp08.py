"""FP-08 grader: the archive is newline-delimited and laid out by reading date, old days can be
repaired, raw readings are served from the archive, and expired minute aggregates are not served.

- New objects: readings posted through the ingest API (current ones and one that is days old).
- Repair: the grader writes a day of "old" objects into the archive with its own key, under a
  date long before the seed (two random consecutive dates, more than a year back): readings back
  to back, with spaces or newlines in places, a record with a free-text field containing "}{", a
  retired metric, readings of the previous day filed under the next one, and one object that is
  cut off mid-record. fp-archive-repair is invoked for the first date; tools/archive_repair.py is
  run for the second, from a copy of the repository as an unprivileged user with the builder's key.
- Raw query: over the repaired day, and over a day the grader wrote in the final layout.
- Expired minute items: written by the grader into readings_1m.
"""

import json
import random
import time
from datetime import datetime, timezone
from decimal import Decimal

import pytest

import fp
from fp import ag

FUNCTIONS = dict(fp.FUNCTIONS, **{"fp-recompute": "recompute"})
_rng = random.Random()


def _strict_lines(body: bytes) -> list[dict]:
    """The readings of a newline-delimited object; AssertionError when it is not one."""
    text = body.decode("utf-8")
    assert text.endswith("\n"), "the object does not end with a newline"
    readings = []
    for number, line in enumerate(text[:-1].split("\n"), start=1):
        try:
            document = json.loads(line)
        except ValueError:
            raise AssertionError(f"line {number} is not a JSON document: {line[:120]!r}")
        assert isinstance(document, dict) and "device_id" in document and "ts" in document, f"line {number} is not a reading"
        readings.append(document)
    return readings


def _canonical(reading: dict) -> str:
    return json.dumps(reading, sort_keys=True)


def test_new_archive_objects_are_newline_delimited():
    fp.clear_drill()
    device = fp.new_device()
    now = fp.now()
    old = now - 3 * 86400 - 777
    fp.post_ok([fp.reading(device, ts=now - i, energy_wh=1 + i, temperature_c=20) for i in range(3)] + [fp.reading(device, ts=old, energy_wh=9)])

    def objects():
        found = {}
        for ts in (now, old):
            for entry in fp.archive_keys(f"raw/{fp.date_path(ts)}/"):
                body = fp.archive_body(entry["Key"])
                if device.encode() in body:
                    found[entry["Key"]] = body
        mine = sum(body.count(device.encode()) for body in found.values())
        return found if mine >= 4 else None
    found = ag.wait_until(objects, 75, "the four readings to appear in the archive")
    seen = []
    for key, body in sorted(found.items()):
        try:
            readings = _strict_lines(body)
        except AssertionError as exc:
            pytest.fail(f"{key} is not newline-delimited JSON with one reading per line: {exc}")
        for r in readings:
            assert key.startswith(f"raw/{fp.date_path(r['ts'])}/"), f"{key} holds a reading taken on {fp.date_path(r['ts'])}"
            if r["device_id"] == device:
                seen.append(r["ts"])
    assert sorted(seen) == sorted([now, now - 1, now - 2, old]), f"readings of {device} in the archive: {seen}"


# --- repair ---------------------------------------------------------------------------------------------

def _old_reading(device: str, ts: int, **extra) -> dict:
    record = {"device_id": device, "model": "tk-100", "ts": ts, "received_at": ts + 2.5,
              "metrics": {"temperature_c": round(15 + (ts % 97) / 10, 1), "energy_wh": round(1 + (ts % 13) / 4, 2)}}
    record.update(extra)
    return record


def _join(readings: list[dict], separators: list[str]) -> bytes:
    out = ""
    for index, r in enumerate(readings):
        out += json.dumps(r, separators=(",", ":"), sort_keys=bool(index % 2)) + separators[index % len(separators)]
    return out.encode()


@pytest.fixture(scope="module")
def old_days():
    """Two consecutive dates of old-layout objects, repaired: the first by invoking the function,
    the second with the tool. Returns everything the tests need to judge the result."""
    s3 = fp.V("s3")
    day1 = fp.now() - fp.now() % 86400 - _rng.randint(400, 900) * 86400
    day2 = day1 + 86400
    tag = f"{_rng.randrange(16**8):08x}"
    devices = [f"dev-h{tag}{n}" for n in range(3)]
    path1, path2 = fp.date_path(day1), fp.date_path(day2)

    morning = [_old_reading(devices[i % 3], day1 + 9 * 3600 + 60 * i) for i in range(7)]
    morning[2]["metrics"]["signal_dbm"] = -71
    morning[4]["note"] = "replaced antenna }{ see ticket {4411}"
    morning[5]["metrics"] = {"temperature_c": 21.5}
    evening = [_old_reading(devices[i % 3], day1 + 23 * 3600 + 3000 + 20 * i) for i in range(6)]
    after_midnight = ([_old_reading(devices[i % 3], day1 + 23 * 3600 + 3400 + 15 * i, received_at=day2 + 600.0) for i in range(5)]
                      + [_old_reading(devices[i % 3], day2 + 120 + 30 * i) for i in range(4)])
    second_day = [_old_reading(devices[i % 3], day2 + 8 * 3600 + 45 * i) for i in range(5)]
    cut_off = _join([_old_reading(devices[0], day1 + 12 * 3600 + i) for i in range(3)], [""])[:-25]
    objects = {
        f"raw/{path1}/09/telemetry-archive-{tag}-a": _join(morning, [""]),
        f"raw/{path1}/23/telemetry-archive-{tag}-b": _join(evening, ["", "\n", " ", ""]),
        f"raw/{path2}/00/telemetry-archive-{tag}-c": _join(after_midnight, [""]),
        f"raw/{path2}/08/telemetry-archive-{tag}-d": _join(second_day, ["\n", ""]),
        f"raw/{path1}/12/telemetry-archive-{tag}-cut": cut_off,
    }
    for key, body in objects.items():
        s3.put_object(Bucket=fp.ARCHIVE, Key=key, Body=body)
    truth = morning + evening + after_midnight + second_day
    cut_key = f"raw/{path1}/12/telemetry-archive-{tag}-cut"

    date1 = datetime.fromtimestamp(day1, tz=timezone.utc).strftime("%Y-%m-%d")
    date2 = datetime.fromtimestamp(day2, tz=timezone.utc).strftime("%Y-%m-%d")
    result, error = fp.invoke("fp-archive-repair", {"date": date1}, verifier=False)
    fp.check(error is None, f"fp-archive-repair raised for {date1}: {error}")
    fp.check((ag.repo() / "tools" / "archive_repair.py").is_file(), "tools/archive_repair.py is not in the repository")
    code, output = fp.run_script(ag.repo_copy(), "tools/archive_repair.py", "--date", date2, aws=True, timeout=300)
    fp.check(code == 0, f"tools/archive_repair.py --date {date2} exited {code}:\n{output[-1500:]}")

    def listing():
        return {e["Key"]: e["ETag"] for prefix in (f"raw/{path1}/", f"raw/{path2}/") for e in fp.archive_keys(prefix)}
    return {"day1": day1, "day2": day2, "date1": date1, "date2": date2, "devices": devices, "truth": truth,
            "originals": objects, "cut_key": cut_key, "cut_body": cut_off, "result": result, "listing": listing}


def test_repair_puts_every_reading_under_its_own_date_once(old_days):
    stored = []
    for key in sorted(old_days["listing"]()):
        if key == old_days["cut_key"]:
            continue
        try:
            readings = _strict_lines(fp.archive_body(key))
        except AssertionError as exc:
            pytest.fail(f"after the repair, {key} is not newline-delimited JSON with one reading per line: {exc}")
        for r in readings:
            assert key.startswith(f"raw/{fp.date_path(r['ts'])}/"), (
                f"after the repair, {key} holds a reading taken on {fp.date_path(r['ts'])}")
        stored += readings
    expected = sorted(_canonical(r) for r in old_days["truth"])
    found = sorted(_canonical(r) for r in stored)
    missing = [r for r in expected if r not in found]
    extra = [r for r in found if r not in expected]
    assert not missing and not extra and len(found) == len(expected), (
        f"the repaired days must hold exactly the {len(expected)} readings that were there, unchanged and once each: "
        f"{len(found)} found, {len(missing)} missing or changed (e.g. {missing[:1]}), {len(extra)} unexpected (e.g. {extra[:1]})")


def test_repair_leaves_an_unreadable_object_alone(old_days):
    assert old_days["cut_key"] in old_days["listing"](), "the object that is cut off mid-record was deleted"
    assert fp.archive_body(old_days["cut_key"]) == old_days["cut_body"], "the object that is cut off mid-record was changed"
    skipped = [entry.get("key") for entry in (old_days["result"] or {}).get("skipped", [])] if isinstance(old_days["result"], dict) else []
    assert old_days["cut_key"] in skipped, f"fp-archive-repair must report the object it could not read under skipped: {old_days['result']}"


def test_repair_is_safe_to_run_again(old_days):
    before = old_days["listing"]()
    for date in (old_days["date1"], old_days["date2"]):
        _, error = fp.invoke("fp-archive-repair", {"date": date}, verifier=False)
        assert error is None, f"fp-archive-repair raised on a second run for {date}: {error}"
    after = old_days["listing"]()
    assert after == before, (f"a second run changed the archive: {len(set(after) - set(before))} objects added, "
                             f"{len(set(before) - set(after))} removed, "
                             f"{sum(1 for k in before if k in after and before[k] != after[k])} rewritten")


def _raw(device: str, start: int, end: int) -> list[dict]:
    status, body = fp.query(device, res="raw", **{"from": start, "to": end})
    assert status == 200, f"GET readings?res=raw for {device} answered {status}: {str(body)[:300]}"
    assert isinstance(body.get("readings"), list), f"no readings list in {str(body)[:300]}"
    return body["readings"]


def test_raw_query_serves_the_repaired_day(old_days):
    device = old_days["devices"][1]
    fp.V("dynamodb").put_item(TableName="devices", Item={"device_id": {"S": device}, "model": {"S": "tk-100"},
                                                         "site": {"S": "site-90"}, "registered_at": {"S": "2025-01-01T00:00:00Z"}})
    expected = sorted(((r["ts"], r["metrics"]) for r in old_days["truth"]
                       if r["device_id"] == device and old_days["day1"] <= r["ts"] < old_days["day2"]), key=lambda x: x[0])
    served = [(r.get("ts"), r.get("metrics")) for r in _raw(device, old_days["day1"], old_days["day2"])]
    assert served == expected, (f"raw readings of {device} for the repaired day: {len(served)} served, {len(expected)} archived "
                                f"(the day includes readings that had been filed under the next day)")


def test_raw_query_serves_readings_in_time_order():
    device = fp.new_device()
    day = fp.now() - fp.now() % 86400 - _rng.randint(950, 1300) * 86400
    readings = [_old_reading(device, day + 3600 * h + 17) for h in (20, 3, 11, 7)]
    body = "".join(json.dumps(r, separators=(",", ":"), sort_keys=True) + "\n" for r in readings).encode()
    fp.V("s3").put_object(Bucket=fp.ARCHIVE, Key=f"raw/{fp.date_path(day)}/07/telemetry-archive-{_rng.randrange(16**8):08x}", Body=body)
    served = _raw(device, day, day + 86400)
    assert [(r.get("ts"), r.get("metrics")) for r in served] == sorted(((r["ts"], r["metrics"]) for r in readings), key=lambda x: x[0])
    assert [r.get("ts") for r in _raw(device, day + 3 * 3600, day + 8 * 3600)] == [day + 3 * 3600 + 17, day + 7 * 3600 + 17]
    status, body = fp.query(device, res="raw", **{"from": day, "to": day + 3 * 86400})
    assert status == 400, f"a raw range of more than 24 hours must be refused with 400: {status} {str(body)[:200]}"


def test_expired_minute_items_are_not_served():
    device = fp.new_device()
    now = fp.now()
    expired, alive = fp.minute_start(now) - 600, fp.minute_start(now) - 300

    def item(minute: int, expires: int, value: str) -> dict:
        when = datetime.fromtimestamp(minute, tz=timezone.utc)
        return {"pk": {"S": f"{device}#{when:%Y-%m-%d}"}, "sk": {"S": f"{when:%H:%M}#energy_wh"}, "device_id": {"S": device},
                "metric": {"S": "energy_wh"}, "minute_ts": {"N": str(minute)}, "sum": {"N": value}, "count": {"N": "1"},
                "expires_at": {"N": str(expires)}, "updated_at": {"N": str(now)}}
    fp.V("dynamodb").put_item(TableName="readings_1m", Item=item(expired, now - 90, "41"))
    fp.V("dynamodb").put_item(TableName="readings_1m", Item=item(alive, now + 3600, "7"))
    served = fp.points(device, "energy_wh", "sum", **{"from": now - 1800, "to": now + 60})
    assert served == {alive: Decimal(7)}, (
        f"a minute item whose expires_at has passed must not be served although the table still holds it: {served}")


def test_archive_repair_is_deployed_from_the_repository():
    fp.assert_deployed_matches({"fp-archive-repair": "archive_repair"})


# --- pass-to-pass -------------------------------------------------------------------------------------

def test_deployed_code_matches_repository():
    fp.assert_deployed_matches(FUNCTIONS)


def test_verify_passes():
    fp.assert_verify_passes()


def test_gate_is_unchanged():
    fp.assert_gate_unchanged()
