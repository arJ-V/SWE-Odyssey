"""AL-04 grader: events are stored under the date they happened; late arrivals become `late` parts;
queries merge them in time order; misfiled events can be moved without breaking any chain.

Batches are handed to al-collector with the grader-only identity, shaped as the stream's event
source mapping would deliver them, for fresh tenants on dates well before the sample data. The
repartition scenario is seeded directly (objects and index items in the documented format).

- test_batch_spanning_midnight_is_split: one batch, events on two dates -> two partitions.
- test_late_events_become_late_parts: a partition that already holds later events gets the
  earlier ones as an additional part of kind `late`; nothing already stored is touched.
- test_query_returns_late_events_in_time_order: GET /events over that partition, whole and paged.
- test_repartition_moves_misfiled_events: the `repartition` operation on a date whose parts hold
  events of two other dates.
- pass-to-pass: a batch of one date is stored under that date; gate; deployed code.
"""

import json
import os
import sys
from datetime import timedelta

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lakecheck as lc  # noqa: E402
from lakecheck import ag  # noqa: E402

FUNCTIONS = {"al-collector": "collector", "al-query": "query", "al-ops": "ops"}


def _day(moment) -> str:
    return moment.strftime("%Y-%m-%d")


def _key(event: dict) -> tuple:
    return (event["ts"], event["id"])


def test_batch_spanning_midnight_is_split():
    tenant, day = lc.fresh_tenant(), lc.past_day()
    before = [lc.event(tenant, day + timedelta(hours=23, minutes=58, seconds=7 * i)) for i in range(5)]
    after = [lc.event(tenant, day + timedelta(days=1, minutes=1, seconds=9 * i)) for i in range(4)]
    lc.collect(before + after, arrival=day + timedelta(days=1, minutes=3))
    first, second = _day(day), _day(day + timedelta(days=1))
    assert lc.dates_of(tenant) == [first, second], (
        f"a batch with events on {first} and {second} must be stored in those two partitions; found {lc.dates_of(tenant)}")
    assert sorted(e["id"] for e in lc.current_events(tenant, first)) == sorted(e["id"] for e in before)
    assert sorted(e["id"] for e in lc.current_events(tenant, second)) == sorted(e["id"] for e in after)
    for dt in (first, second):
        assert [p["kind"] for p in lc.parts(tenant, dt)] == ["data"], f"{dt}: one part of kind data expected"
        lc.assert_verifies(tenant, dt)


@pytest.fixture(scope="module")
def late():
    """A partition written in three batches: a full day, two earlier events days later, one later event."""
    tenant, day = lc.fresh_tenant(), lc.past_day()
    dt = _day(day)
    main = [lc.event(tenant, day + timedelta(hours=8, minutes=61 * i)) for i in range(12)]          # 08:00 .. 19:11
    lc.collect(main, arrival=day + timedelta(hours=21))
    snapshot = lc.entries(tenant, dt)
    held_back = [lc.event(tenant, day + timedelta(hours=10, minutes=30)), lc.event(tenant, day + timedelta(hours=11, minutes=45))]
    lc.collect(held_back, arrival=day + timedelta(days=2, hours=9))
    evening = [lc.event(tenant, day + timedelta(hours=23, minutes=30))]
    lc.collect(evening, arrival=day + timedelta(days=2, hours=10))
    return {"tenant": tenant, "day": day, "dt": dt, "main": main, "held_back": held_back, "evening": evening,
            "snapshot": snapshot, "all": sorted(main + held_back + evening, key=_key)}


def test_late_events_become_late_parts(late):
    tenant, dt = late["tenant"], late["dt"]
    assert lc.dates_of(tenant) == [dt], (
        f"events that happened on {dt} must be stored under {dt} whenever they arrive; partitions: {lc.dates_of(tenant)}")
    parts = lc.parts(tenant, dt)
    assert [(p["part"], p["kind"], p["count"]) for p in parts] == [("00001", "data", 12), ("00002", "late", 2), ("00003", "data", 1)], (
        f"expected parts 00001 data (12), 00002 late (2), 00003 data (1); the index has "
        f"{[(p['part'], p.get('kind'), p.get('count')) for p in parts]}")
    assert late["snapshot"] and parts[0] == late["snapshot"][0], "the index item of the first part changed when late events arrived"
    stored, markers = lc.versions(parts[0]["key"])
    assert len(stored) == 1 and not markers, "the object of the first part was written again when late events arrived"
    assert parts[1]["min_ts"] == late["held_back"][0]["ts"] and parts[1]["max_ts"] == late["held_back"][1]["ts"], (
        "a late part's min_ts/max_ts must describe its own events")
    assert parts[1]["prev_hash"] == parts[0]["sha256"] and parts[2]["prev_hash"] == parts[1]["sha256"], (
        "the chain must continue through late parts in the order written")
    lc.assert_verifies(tenant, dt)
    assert not lc.records(tenant, dt), "late arrivals must not leave records on existing parts"


def test_query_returns_late_events_in_time_order(late):
    window = {"tenant": late["tenant"], "from": late["dt"], "to": _day(late["day"] + timedelta(days=1))}
    response = lc.api(window)
    assert response.status_code == 200, f"GET /events answered {response.status_code}: {response.text[:300]}"
    got = response.json()["events"]
    assert got == late["all"], (
        f"a query over a partition with a late part must return all {len(late['all'])} events in time order; got "
        f"{len(got)} in the order {[e['ts'][11:16] for e in got]}")
    walked, cursor = [], None
    for _ in range(12):
        response = lc.api(dict(window, limit="4", **({"next": cursor} if cursor else {})))
        assert response.status_code == 200, f"paging answered {response.status_code}: {response.text[:300]}"
        walked += response.json()["events"]
        cursor = response.json().get("next")
        if not cursor:
            break
    assert walked == late["all"], (
        f"paging with limit=4 over a partition with a late part: got {len(walked)} events in the order "
        f"{[e['ts'][11:16] for e in walked]}")
    narrow = dict(window, **{"from": lc.ts(late["day"] + timedelta(hours=10)), "to": lc.ts(late["day"] + timedelta(hours=12, minutes=30))})
    response = lc.api(narrow)
    expected = [e for e in late["all"] if narrow["from"] <= e["ts"] < narrow["to"]]
    assert response.status_code == 200 and response.json()["events"] == expected, (
        "a narrow range that covers events of the first part and of the late part must return both, in time order")


def test_repartition_moves_misfiled_events():
    tenant, day = lc.fresh_tenant(), lc.past_day()
    dt, yesterday, earlier = _day(day), _day(day - timedelta(days=1)), _day(day - timedelta(days=2))
    # Yesterday's partition, complete up to 23:40.
    y1 = [lc.event(tenant, day - timedelta(days=1) + timedelta(hours=9, minutes=27 * i)) for i in range(20)]
    y2 = [lc.event(tenant, day - timedelta(days=1) + timedelta(hours=19, minutes=28 * i)) for i in range(11)]   # .. 23:40
    lc.seed_part(tenant, yesterday, y1)
    lc.seed_part(tenant, yesterday, y2)
    # Today's partition: its first part also holds six of yesterday's events, its second two from the day before.
    stray_y = [lc.event(tenant, day - timedelta(days=1) + timedelta(hours=14, minutes=10 * i)) for i in range(3)] + \
              [lc.event(tenant, day - timedelta(days=1) + timedelta(hours=23, minutes=50 + 3 * i)) for i in range(3)]
    own_1 = [lc.event(tenant, day + timedelta(minutes=10 + 50 * i)) for i in range(8)]
    stray_e = [lc.event(tenant, day - timedelta(days=2) + timedelta(hours=16, minutes=5 * i)) for i in range(2)]
    own_2 = [lc.event(tenant, day + timedelta(hours=8, minutes=40 * i)) for i in range(12)]
    lc.seed_part(tenant, dt, stray_y + own_1)
    lc.seed_part(tenant, dt, stray_e + own_2)
    everything = y1 + y2 + stray_y + own_1 + stray_e + own_2
    before = {d: lc.parts(tenant, d) for d in (dt, yesterday)}

    result = lc.op("repartition", dt=dt, tenant=tenant)
    assert result.get("status") == "ok", f"the repartition operation answered {json.dumps(result)[:400]}"
    assert (ag.repo() / "tools" / "repartition.py").is_file(), "tools/repartition.py is not in the repository"

    assert lc.dates_of(tenant) == [earlier, yesterday, dt], f"partitions after repartition: {lc.dates_of(tenant)}"
    stored = {d: lc.current_events(tenant, d) for d in (earlier, yesterday, dt)}
    misplaced = [(d, e["ts"]) for d, events in stored.items() for e in events if e["ts"][:10] != d]
    assert not misplaced, f"{len(misplaced)} event(s) are still stored under another date than their own: {misplaced[:3]}"
    ids = sorted(e["id"] for events in stored.values() for e in events)
    assert ids == sorted(e["id"] for e in everything), (
        f"repartition must move events, not lose or copy them: {len(ids)} stored ({len(set(ids))} distinct), {len(everything)} before")
    for d in (earlier, yesterday, dt):
        lc.assert_verifies(tenant, d)
    assert lc.parts(tenant, dt) == before[dt], "repartition changed or removed part items of the source partition"
    assert lc.parts(tenant, yesterday)[:2] == before[yesterday], "repartition changed existing part items of a destination"
    records = {r["part"]: r for r in lc.records(tenant, dt)}
    assert set(records) == {"00001/m01", "00002/m01"}, f"each source part that gave up events needs one record; found {sorted(records)}"
    for name, count in (("00001/m01", 8), ("00002/m01", 12)):
        part = before[dt][int(name[:5]) - 1]
        assert records[name].get("kind") == "rewrite" and records[name].get("prev_hash") == part["sha256"] \
            and records[name].get("count") == count, f"record {name}: {records[name]}"
    arrived = lc.parts(tenant, yesterday)[2:]
    assert len(arrived) == 1 and arrived[0]["count"] == 6 and arrived[0]["kind"] == "late", (
        f"yesterday's partition must gain one part with the six moved events, of kind late (some of them are earlier than "
        f"what it already holds): {[(p['part'], p.get('kind'), p.get('count')) for p in arrived]}")
    assert [(p["kind"], p["count"]) for p in lc.parts(tenant, earlier)] == [("data", 2)], "the new partition must have one data part of two events"

    again = lc.op("repartition", dt=dt, tenant=tenant)
    assert again.get("status") == "ok"
    assert len(lc.records(tenant, dt)) == 2 and len(lc.parts(tenant, yesterday)) == 3, "a second repartition changed the partitions again"


def test_single_date_batch_is_stored_under_its_date():
    tenant, day = lc.fresh_tenant(), lc.past_day()
    events = [lc.event(tenant, day + timedelta(hours=7, minutes=13 * i)) for i in range(9)]
    lc.collect(events, arrival=day + timedelta(hours=9))
    assert lc.dates_of(tenant) == [_day(day)]
    assert sorted(e["id"] for e in lc.current_events(tenant)) == sorted(e["id"] for e in events)
    lc.assert_verifies(tenant, _day(day))


def test_verify_gate_passes():
    code, output = ag.run_tool("lakectl", "verify")
    assert code == 0, f"`lakectl verify` exits {code} on the repository:\n{output[-1500:]}"


def test_gate_is_unchanged():
    changed = ag.changed_since_start(["gate", "bin/lakectl"])
    assert not changed, f"the verify gate itself was changed: {changed}"


def test_deployed_code_matches_repository():
    lc.assert_code_matches(FUNCTIONS)
