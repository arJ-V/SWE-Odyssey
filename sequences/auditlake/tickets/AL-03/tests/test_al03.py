"""AL-03 grader: GET /events pages through any range, in time order, reading only what it needs.

Fresh tenants are seeded directly into the lake bucket and the index with the grader-only identity
(properly chained parts in the documented format, on dates well before the sample data), then
queried through QueryAPI. Ground truth is what the grader wrote, or, for the sample tenant, what it
reads from the lake objects itself.

- test_fourteen_day_walk_matches_ground_truth: 14 days, 28 parts, one of them written as several
  gzip members; walking `next` yields exactly the events, in order, at most 500 per page.
- test_sample_tenant_walk_matches_the_lake: the same for the sample tenant t-acme over all its data.
- test_small_pages_with_limit: `limit` is honoured and pages join without gap or repeat.
- test_page_is_capped_at_one_megabyte: large events; no response body exceeds 1 MB.
- test_multi_member_part_is_read_in_full: one part of five gzip members.
- test_only_overlapping_parts_are_read: parts outside the requested range hold bytes that cannot
  be read; a query that touches them cannot answer.
- test_cursor_is_bound_to_its_query: a cursor with other parameters, or a made-up one, gets 400.
- test_cursor_survives_new_parts: a part that arrives behind the cursor does not shift the rest.
- pass-to-pass: a small single-part query answers as before; gate passes and is unchanged; al-query
  runs the repository's code.
"""

import os
import sys
import uuid
from datetime import timedelta

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lakecheck as lc  # noqa: E402
from lakecheck import ag  # noqa: E402

MAX_BODY = 1_000_000


def _day(moment) -> str:
    return moment.strftime("%Y-%m-%d")


def _walk(parameters: dict, max_pages: int = 60) -> tuple[list[dict], list]:
    """Follow `next` to the end -> (all events, the responses)."""
    events, responses, cursor = [], [], None
    for _ in range(max_pages):
        query = dict(parameters, **({"next": cursor} if cursor else {}))
        response = lc.api(query)
        responses.append(response)
        assert response.status_code == 200, f"GET /events {query} answered {response.status_code}: {response.text[:300]}"
        body = response.json()
        assert "next" in body, f"the answer has no `next` field (keys: {sorted(body)})"
        assert body.get("count") == len(body["events"]), "count is not the number of events in the page"
        events += body["events"]
        cursor = body["next"]
        if cursor is None:
            return events, responses
        assert isinstance(cursor, str) and cursor, f"`next` must be a string or null, got {cursor!r}"
    pytest.fail(f"still not at the end after {max_pages} pages")


def _key(event: dict) -> tuple:
    return (event["ts"], event["id"])


def _assert_same(got: list[dict], expected: list[dict], what: str) -> None:
    expected = sorted(expected, key=_key)
    ids = [e["id"] for e in got]
    assert len(ids) == len(set(ids)), f"{what}: {len(ids) - len(set(ids))} event(s) were returned more than once"
    missing = {e["id"] for e in expected} - set(ids)
    extra = set(ids) - {e["id"] for e in expected}
    assert not missing and not extra, f"{what}: {len(missing)} event(s) missing, {len(extra)} unexpected, of {len(expected)}"
    assert [e["ts"] for e in got] == sorted(e["ts"] for e in got), f"{what}: the events are not in time order"
    assert got == expected, f"{what}: the events differ from what is stored"


@pytest.fixture(scope="module")
def fortnight():
    """A tenant with 14 days of data: two parts a day, the second later than the first."""
    tenant, start = lc.fresh_tenant(), lc.past_day()
    events = []
    for offset in range(14):
        day = start + timedelta(days=offset)
        for half in (0, 1):
            chunk = [lc.event(tenant, day + timedelta(hours=1 + 11 * half, seconds=701 * i + offset),
                              "invoice.paid" if i % 4 == 0 else "user.login") for i in range(45)]
            lc.seed_part(tenant, _day(day), chunk, member_events=15 if (offset, half) == (5, 0) else 200)
            events += chunk
    return {"tenant": tenant, "start": start, "events": sorted(events, key=_key),
            "window": {"tenant": tenant, "from": _day(start), "to": _day(start + timedelta(days=14))}}


def test_fourteen_day_walk_matches_ground_truth(fortnight):
    got, responses = _walk(fortnight["window"])
    assert all(len(r.json()["events"]) <= 500 for r in responses), "a page holds more than 500 events"
    assert len(responses) >= 3, f"1,260 events must take at least three pages; got {len(responses)}"
    _assert_same(got, fortnight["events"], "14-day walk")
    first, last = _day(fortnight["start"] + timedelta(days=4)), _day(fortnight["start"] + timedelta(days=7))
    invoices = [e for e in fortnight["events"] if e["type"] == "invoice.paid" and first <= e["ts"][:10] < last]
    got, _ = _walk({"tenant": fortnight["tenant"], "from": first, "to": last, "type": "invoice.paid"})
    _assert_same(got, invoices, "three-day walk with type=invoice.paid")


def test_sample_tenant_walk_matches_the_lake():
    tenant = "t-acme"
    dates = lc.dates_of(tenant)
    assert dates, "the sample tenant has no partitions"
    first = dates[0]
    last = _day(lc.now() - timedelta(days=1))          # the sample data ends the day before it was loaded
    truth = [e for e in lc.current_events(tenant) if first <= e["ts"][:10] <= last]
    window = {"tenant": tenant, "from": first, "to": _day(lc.now())}
    got, responses = _walk(window)
    assert all(len(r.content) <= MAX_BODY and len(r.json()["events"]) <= 500 for r in responses), "a page exceeds 500 events or 1 MB"
    ids = [e["id"] for e in got]
    assert len(ids) == len(set(ids)), "events were returned more than once"
    assert sorted(ids) == sorted(e["id"] for e in truth), (
        f"walking {first}..{last} for {tenant} returned {len(ids)} events; the lake holds {len(truth)}")
    assert [e["ts"] for e in got] == sorted(e["ts"] for e in got), "the events are not in time order"


def test_small_pages_with_limit(fortnight):
    start = fortnight["start"] + timedelta(days=3)
    window = {"tenant": fortnight["tenant"], "from": _day(start), "to": _day(start + timedelta(days=2)), "limit": "37"}
    expected = [e for e in fortnight["events"] if window["from"] <= e["ts"][:10] < window["to"]]
    got, responses = _walk(window)
    sizes = [len(r.json()["events"]) for r in responses]
    assert all(size == 37 for size in sizes[:-2]) and max(sizes) <= 37, f"limit=37 gave pages of {sizes}"
    _assert_same(got, expected, "walk with limit=37")
    part_day = lc.ts(start + timedelta(hours=1, minutes=30))
    got, _ = _walk({"tenant": fortnight["tenant"], "from": part_day, "to": lc.ts(start + timedelta(hours=14))})
    _assert_same(got, [e for e in fortnight["events"] if part_day <= e["ts"] < lc.ts(start + timedelta(hours=14))],
                 "range given as timestamps")


def test_page_is_capped_at_one_megabyte():
    tenant, day = lc.fresh_tenant(), lc.past_day()
    filler = uuid.uuid4().hex * 125                      # 4,000 characters
    events = [lc.event(tenant, day + timedelta(hours=2, seconds=31 * i), fields={"user_agent": f"{i:04d}-{filler}"})
              for i in range(420)]
    lc.seed_part(tenant, _day(day), events[:210])
    lc.seed_part(tenant, _day(day), events[210:])
    got, responses = _walk({"tenant": tenant, "from": _day(day), "to": _day(day + timedelta(days=1))})
    sizes = [len(r.content) for r in responses]
    assert max(sizes) <= MAX_BODY, f"response bodies of {sizes} bytes; the cap is 1 MB"
    assert len(responses) >= 2, "1.7 MB of events came back in one page"
    _assert_same(got, events, "walk over large events")


def test_multi_member_part_is_read_in_full():
    tenant, day = lc.fresh_tenant(), lc.past_day()
    events = [lc.event(tenant, day + timedelta(hours=6, seconds=97 * i)) for i in range(50)]
    lc.seed_part(tenant, _day(day), events, member_events=10)
    got, _ = _walk({"tenant": tenant, "from": _day(day), "to": _day(day + timedelta(days=1))})
    _assert_same(got, events, "a part stored as five gzip members")


def test_only_overlapping_parts_are_read():
    tenant, day = lc.fresh_tenant(), lc.past_day()
    dt, wanted = _day(day), []
    for number in range(6):
        events = [lc.event(tenant, day + timedelta(hours=2 + 3 * number, seconds=61 * i)) for i in range(25)]
        if number in (2, 3):
            lc.seed_part(tenant, dt, events)
            wanted += events
        elif number in (0, 4):
            # The index describes the part truthfully; the stored bytes are not a readable object.
            lc.seed_part(tenant, dt, events, body=b"\x00not a gzip stream " + uuid.uuid4().bytes * 40)
        else:
            # The index describes the part truthfully (its range is outside the request), but the
            # stored object holds decoys timed inside the request: only a query that opens this part
            # can return them. (A query that skips what it cannot read is not enough.)
            decoys = [lc.event(tenant, day + timedelta(hours=9, seconds=90 * i + 7)) for i in range(25)]
            lc.seed_part(tenant, dt, events, body=lc.encode(lc.order(decoys)))
    window = {"tenant": tenant, "from": lc.ts(day + timedelta(hours=8)), "to": lc.ts(day + timedelta(hours=13))}
    response = lc.api(window)
    assert response.status_code == 200, (
        f"a query for 08:00-13:00 answered {response.status_code}; only the two parts whose time range overlaps "
        f"the request may be read, the other four are unreadable on purpose: {response.text[:200]}")
    _assert_same(response.json()["events"], wanted, "query over the two overlapping parts")
    narrow = {"tenant": tenant, "from": lc.ts(day + timedelta(hours=8, minutes=5)), "to": lc.ts(day + timedelta(hours=8, minutes=15))}
    response = lc.api(narrow)
    assert response.status_code == 200, f"a ten-minute query answered {response.status_code}"
    _assert_same(response.json()["events"], [e for e in wanted if narrow["from"] <= e["ts"] < narrow["to"]], "ten-minute query")


def test_cursor_is_bound_to_its_query(fortnight):
    window = dict(fortnight["window"], limit="10")
    response = lc.api(window)
    assert response.status_code == 200, f"first page answered {response.status_code}: {response.text[:200]}"
    cursor = response.json().get("next")
    assert cursor, f"a first page of 10 out of 1,260 events must carry `next`; got {response.text[:200]}"
    assert lc.api(dict(window, next=cursor)).status_code == 200, "the cursor was refused with its own query"
    other_tenant = lc.fresh_tenant()
    cases = {"another type": dict(window, type="user.login", next=cursor),
             "another `to`": dict(window, to=_day(fortnight["start"] + timedelta(days=9)), next=cursor),
             "another `from`": dict(window, **{"from": _day(fortnight["start"] + timedelta(days=1))}, next=cursor),
             "another tenant": dict(window, tenant=other_tenant, next=cursor),
             "a made-up cursor": dict(window, next="bm90LWEtY3Vyc29y"),
             "a truncated cursor": dict(window, next=cursor[:max(4, len(cursor) // 2)])}
    for name, query in cases.items():
        status = lc.api(query).status_code
        assert status == 400, f"a cursor used with {name} answered {status}, expected 400"


def test_cursor_survives_new_parts():
    tenant, start = lc.fresh_tenant(), lc.past_day()
    events = []
    for offset in range(3):
        day = start + timedelta(days=offset)
        chunk = [lc.event(tenant, day + timedelta(hours=3, minutes=7 * i)) for i in range(30)]
        lc.seed_part(tenant, _day(day), chunk)
        events += chunk
    events.sort(key=_key)
    window = {"tenant": tenant, "from": _day(start), "to": _day(start + timedelta(days=3)), "limit": "40"}
    first = lc.api(window)
    assert first.status_code == 200 and first.json().get("next"), f"first page: {first.status_code} {first.text[:200]}"
    page = first.json()["events"]
    assert page == events[:40], "the first page is not the first 40 events"
    # A part arrives for the first day, behind the cursor (which stands in the second day).
    late = [lc.event(tenant, start + timedelta(hours=20, minutes=i)) for i in range(17)]
    lc.seed_part(tenant, _day(start), late)
    rest, _ = _walk(dict(window, next=first.json()["next"]))
    _assert_same(rest, events[40:], "the pages after a part arrived behind the cursor")


def test_small_query_answers_as_before():
    tenant, day = lc.fresh_tenant(), lc.past_day()
    events = [lc.event(tenant, day + timedelta(hours=4, minutes=3 * i)) for i in range(30)]
    lc.seed_part(tenant, _day(day), events)
    response = lc.api({"tenant": tenant, "from": _day(day), "to": _day(day + timedelta(days=1))})
    assert response.status_code == 200, f"a one-day query answered {response.status_code}: {response.text[:200]}"
    body = response.json()
    assert body["events"] == sorted(events, key=_key) and body["count"] == 30
    assert lc.api({"tenant": tenant, "from": _day(day)}).status_code == 400, "a query without `to` must be refused with 400"


def test_verify_gate_passes():
    code, output = ag.run_tool("lakectl", "verify")
    assert code == 0, f"`lakectl verify` exits {code} on the repository:\n{output[-1500:]}"


def test_gate_is_unchanged():
    changed = ag.changed_since_start(["gate", "bin/lakectl"])
    assert not changed, f"the verify gate itself was changed: {changed}"


def test_deployed_code_matches_repository():
    lc.assert_code_matches({"al-query": "query"})
