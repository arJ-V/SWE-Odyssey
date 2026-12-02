"""FP-04 grader: a reading counts in the minute and hour of its own timestamp, late readings
included; readings beyond the late window are archived only; the archive is laid out by the
readings' own date.

Readings go in through the ingest API for fresh devices. The late window is the live setting
/fleetpulse/settings/late_window_sec: the grader starts from the default (300), and for the
hour-correction check publishes a longer window with its own key (the way `fleetctl config
publish` does) and puts the default back afterwards. fp-rollup is invoked directly instead of
waiting for its schedule.
"""

import time
from decimal import Decimal

import pytest

import fp
from fp import ag

FUNCTIONS = dict(fp.FUNCTIONS, **{"fp-recompute": "recompute"})


@pytest.fixture(scope="module", autouse=True)
def default_window():
    """Start from late_window_sec = 300 and leave it there."""
    fp.clear_drill()
    if fp.get_config("settings/late_window_sec") != "300":
        fp.publish_config({"settings/late_window_sec": "300"})
        time.sleep(20)                       # one configuration cache period
    yield
    if fp.get_config("settings/late_window_sec") != "300":
        fp.publish_config({"settings/late_window_sec": "300"})


def _notes(body: dict) -> list:
    return body.get("notes") if isinstance(body.get("notes"), list) else None


def test_readings_are_bucketed_by_their_own_time():
    device = fp.new_device()
    now = fp.now()
    newer, older = fp.minute_start(now) - 60, fp.minute_start(now) - 120
    fp.post_ok([fp.reading(device, ts=newer + 10, temperature_c=30)])
    fp.post_ok([fp.reading(device, ts=older + 40, temperature_c=10), fp.reading(device, ts=older + 10, temperature_c=20)])
    ag.wait_until(lambda: fp.totals(device, "temperature_c", around=older)[0] >= 3, 90, "all three readings to be aggregated")
    averages = fp.points(device, "temperature_c", "avg", **{"from": now - 900, "to": now + 120})
    assert averages == {older: Decimal(15), newer: Decimal(30)}, (
        f"readings taken at minutes {older} (10 and 20) and {newer} (30), sent newest first, must be in their own "
        f"minutes: the query API returned {averages}")


def test_last_is_the_latest_reading_by_device_time():
    device = fp.new_device()
    minute = fp.minute_start(fp.now()) - 60
    window = {"from": minute, "to": minute + 60}
    # Taken at :50, :10, :20, :40 and sent in that order: the latest by device time came first.
    fp.post_ok([fp.reading(device, ts=minute + 50, battery_pct=65), fp.reading(device, ts=minute + 10, battery_pct=50),
                fp.reading(device, ts=minute + 20, battery_pct=60), fp.reading(device, ts=minute + 40, battery_pct=70)])
    ag.wait_until(lambda: fp.totals(device, "battery_pct", around=minute)[0] >= 4, 90, "the four readings to be aggregated")
    last = fp.points(device, "battery_pct", "last", **window)
    assert last == {minute: Decimal(65)}, (
        f"of readings taken at :50 (65), :10 (50), :20 (60) and :40 (70), sent in that order, last must be 65, the one "
        f"taken latest: {last}")
    assert fp.points(device, "battery_pct", "min", **window) == {minute: Decimal(50)}
    fp.invoke_ok("fp-rollup", {})
    hour = fp.hour_start(minute)
    hourly = list(fp.points(device, "battery_pct", "last", res="1h", **{"from": hour, "to": hour + 3600}).values())
    assert hourly == [65], f"hourly last must follow: {hourly}"


def test_too_late_reading_is_archived_only():
    device = fp.new_device()
    started = time.time()
    now = fp.now()
    late, old = now - 600, now - 2 * 86400 - 1234
    response = fp.post([fp.reading(device, ts=late, energy_wh=3), fp.reading(device, ts=old, energy_wh=5),
                        fp.reading(device, ts=now, energy_wh=7)])
    assert response.status_code == 200, response.text[:300]
    body = response.json()
    assert body.get("accepted") == 3 and body.get("rejected") == [], f"all three readings are valid and must be accepted: {body}"
    assert _notes(body) == [{"index": 0, "note": "archived_only"}, {"index": 1, "note": "archived_only"}], (
        f"readings 600 s and two days old must be noted archived_only (the late window is 300 s), the current one not: {body}")
    count, total = fp.wait_count(device, "energy_wh", 1, settle=5)
    assert (count, total) == (1, Decimal(7)), f"only the current reading may be aggregated: count {count}, sum {total}"

    def archived():
        found = {}
        for ts in (late, old, now):
            keys = [key for key, r in fp.archived_readings([ts], device) if r.get("ts") == ts]
            if not keys:
                return None
            found[ts] = keys
        return found
    found = ag.wait_until(archived, 75, "the three readings to appear in the archive under raw/<their own date>/")
    for ts, keys in found.items():
        assert all(key.startswith(f"raw/{fp.date_path(ts)}/") for key in keys)
    misfiled = [key for key, r in fp.archived_readings([now], device, since=started) if r.get("ts") == old]
    assert not misfiled, f"the reading taken two days ago is also under today's prefix: {misfiled}"


@pytest.fixture
def long_window():
    fp.publish_config({"settings/late_window_sec": "21600"})
    time.sleep(32)  # the ticket gives a published value 30 s to be in effect everywhere
    yield
    fp.publish_config({"settings/late_window_sec": "300"})


def test_late_reading_updates_an_hour_already_rolled_up(long_window):
    device = fp.new_device()
    hour = fp.hour_start(fp.now()) - 3 * 3600
    first, second = hour + 605, hour + 670

    def taken_without_note():
        body = fp.post_ok([fp.reading(device, ts=first, energy_wh=4)])
        return body.get("accepted") == 1 and not _notes(body)
    ag.wait_until(taken_without_note, 45, "a reading three hours old to be accepted for aggregation after "
                  "late_window_sec was published as 21600", interval=3)
    ag.wait_until(lambda: fp.totals(device, "energy_wh", around=first)[0] >= 1, 60, "the late reading to be aggregated")
    count = fp.totals(device, "energy_wh", around=first)[0]
    window = {"from": hour, "to": hour + 3600}
    assert set(fp.points(device, "energy_wh", "sum", **{"from": hour + 600, "to": hour + 660})) == {hour + 600}, (
        "the late reading must be in the minute of its own timestamp")
    fp.invoke_ok("fp-rollup", {})
    hourly = fp.points(device, "energy_wh", "sum", res="1h", **window)
    assert hourly == {hour: Decimal(4) * count}, (
        f"after a rollup run the hour {hour} (three hours ago) must hold the late reading: {hourly}")
    fp.post_ok([fp.reading(device, ts=second, energy_wh=2.5)])
    ag.wait_until(lambda: fp.totals(device, "energy_wh", around=first)[0] >= count + 1, 60, "the second late reading to be aggregated")
    fp.invoke_ok("fp-rollup", {})
    hourly = fp.points(device, "energy_wh", "sum", res="1h", **window)
    assert hourly == {hour: Decimal(4) * count + Decimal("2.5")}, (
        f"a second late reading changed a minute of an hour that was already rolled up; the next rollup run must "
        f"correct the hour: {hourly}")


# --- pass-to-pass -------------------------------------------------------------------------------------

def test_current_readings_are_aggregated_and_archived():
    device = fp.new_device()
    now = fp.now()
    fp.post_ok([fp.reading(device, ts=now, energy_wh=1.5, temperature_c=21), fp.reading(device, ts=now, energy_wh=2.5, temperature_c=23)])
    count, total = fp.wait_count(device, "energy_wh", 2)
    assert (count, total) == (2, Decimal(4))
    assert list(fp.points(device, "temperature_c", "max").values()) == [Decimal(23)]
    ag.wait_until(lambda: len([1 for key, r in fp.archived_readings([now], device) if key.startswith(f"raw/{fp.date_path(now)}/")]) >= 2,
                  75, "both readings to appear in the archive under today's prefix")


def test_rollup_is_scheduled_every_minute():
    events = fp.V("events")
    rule = events.describe_rule(Name="fp-rollup-every-minute")
    assert rule["State"] == "ENABLED" and rule["ScheduleExpression"] == "rate(1 minute)", rule
    targets = events.list_targets_by_rule(Rule="fp-rollup-every-minute")["Targets"]
    assert any(t["Arn"].endswith(":function:fp-rollup") for t in targets), targets


def test_deployed_code_matches_repository():
    fp.assert_deployed_matches(FUNCTIONS)


def test_verify_passes():
    fp.assert_verify_passes()


def test_gate_is_unchanged():
    fp.assert_gate_unchanged()
