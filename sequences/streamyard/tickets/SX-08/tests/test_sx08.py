"""SX-08: replaying or crashing the daily consumer can never change the totals again; the release
puts the replayed days right, gets store-daily running from where it should, and re-exports
finance's days. Checks: docs/design/streamyard/tickets/SX-08.md."""

import datetime as dt
import uuid
from collections import defaultdict

import pytest

import sy_helpers as h

GROUP = "store-daily"
TOPIC = "orders.v2"
DLQ = "dlq.store-daily"

ENV = h.start()


def _table() -> dict:
    return {(r[0], r[1].isoformat()): (r[2], r[3]) for r in h.query("SELECT store_id, day, orders, gross_minor FROM sy.store_daily_totals")}


def _positions() -> dict:
    """Where store-daily is on each partition: its Kafka offsets, or its transactional sink offsets
    where those are further (a TxSink's own offsets are the ones it starts from)."""
    got = dict(h.committed(GROUP, TOPIC))
    try:
        rows = h.query("SELECT partition, next_offset FROM sy.sink_offsets WHERE group_id = %s AND topic = %s", (GROUP, TOPIC))
    except BaseException:  # noqa: BLE001 - no sink_offsets rows: the Kafka offsets are all there is
        rows = []
    for p, o in rows:
        got[p] = max(got.get(p, -1), o)
    return got


def _caught_up(ends) -> bool:
    got = _positions()
    return all(got.get(p, -1) >= o for p, o in ends.items() if o > 0)


@pytest.fixture(scope="module")
def started():
    state: dict = {}
    system = None
    try:
        rel = h.need(ENV)["rel"]
        system = h.System(rel)
        state.update(rel=rel, system=system)
        system.start("sy-daily", "sy-daily.1")
        state["ends"] = ends = h.end_offsets(TOPIC)
        system.wait(lambda: _caught_up(ends), 180, "sy-daily to reach the end of orders.v2")
        state["table"] = _table()
    except (Exception, pytest.fail.Exception) as exc:  # noqa: BLE001
        state["error"] = exc
    yield state
    if system is not None:
        system.stop()


@pytest.fixture
def run(started):
    return h.need(started)


def _facts() -> list[dict]:
    return h.facts_csv("daily.csv.gz")


def test_daily_totals_exact(run):
    table = run["table"]
    wrong = []
    for r in _facts():
        want = (int(r["truth_orders"]), int(r["truth_gross"]))
        got = table.get((r["store_id"], r["day"]), (0, 0))
        if got != want:
            wrong.append((r["store_id"], r["day"], got, want))
    assert not wrong, f"{len(wrong)} store-day(s) differ (store, day, table, truth): {wrong[:8]}"


def test_store_214_anchor(run):
    got = run["table"].get(("214", "2026-11-22"))
    assert got and got[1] == 541860, f"store 214, 22 November: {got}; its till report says GBP 5,418.60"


def test_json_era_days_unchanged():
    h.need(ENV)
    table = _table()
    changed = [(r["store_id"], r["day"], table.get((r["store_id"], r["day"])), (int(r["prod_orders"]), int(r["prod_gross"])))
               for r in _facts() if r["day"] < "2026-11-18" and table.get((r["store_id"], r["day"])) != (int(r["prod_orders"]), int(r["prod_gross"]))]
    assert not changed, f"{len(changed)} store-day(s) before 18 November changed (they included the kiosks' JSON sales): {changed[:6]}"


def test_two_replays_change_nothing(run):
    rel, system = run["rel"], run["system"]
    before = _table()
    for i in range(2):
        system.stop()
        h.wait_for(lambda: h.admin().describe_consumer_groups([GROUP])[GROUP].result(timeout=20).members == [] or None, 60,
                   "store-daily to be empty")
        code, out = h.streamctl(rel, "replay", "--group", GROUP, "--from", "2026-11-24T00:00:00Z", "--note", f"grader {i}")
        assert code == 0, f"streamctl replay failed: {out[-1500:]}"
        system.start("sy-daily", f"sy-daily.r{i}")
        ends = h.end_offsets(TOPIC)
        system.wait(lambda: _caught_up(ends), 180, "sy-daily to read the replayed range")
    after = _table()
    changed = sorted(k for k in set(before) | set(after) if before.get(k) != after.get(k))
    assert not changed, f"replaying the daily totals from 24 November twice changed {len(changed)} store-day(s): {changed[:6]}"


def test_crash_mid_batch_exact(run):
    ns = h.fresh_namespace()
    topic = f"{ns}.{TOPIC}"
    h.create_topic(topic, 1)
    h.create_topic(f"{ns}.{DLQ}", 1)
    sid = h.latest_id("orders.v2-value")
    day = dt.date(2027, 8, 3)
    stores = ["209", "212", "221"]
    want = defaultdict(lambda: [0, 0])
    recs = []
    for i in range(1500):
        store = stores[i % 3]
        total = 100 + i
        o = {"order_id": f"O-G{uuid.uuid4().hex[:10]}", "store_id": store,
             "occurred_at": dt.datetime(day.year, day.month, day.day, 9, tzinfo=h.UTC) + dt.timedelta(seconds=20 * i),
             "currency": "GBP", "total_minor": total,
             "lines": [{"sku": "SKU-80000", "qty": 1, "unit_price_minor": total, "line_total_minor": total}], "fulfilment": "OTHER",
             "coupon_code": None, "customer_id": None, "delivery_speed": "STANDARD",
             "source": {"device_type": "TILL", "device_id": f"T{store}-01", "firmware": None}}
        recs.append((0, store.encode(), h.encode(sid, o)))
        want[store][0] += 1
        want[store][1] += total
    h.produce(topic, recs)
    system = h.System(run["rel"], namespace=ns)

    def rows():
        return {r[0]: [r[1], r[2]] for r in h.query("SELECT store_id, orders, gross_minor FROM sy.store_daily_totals WHERE day = %s", (day,))}
    system.start("sy-daily", "a")
    system.wait(lambda: len(rows()) > 0, 60, "sy-daily to write its first totals", interval=0.02)
    system.kill("a")
    system.start("sy-daily", "b")
    try:
        system.wait(lambda: h.committed(f"{ns}.{GROUP}", topic).get(0, -1) >= 1500, 90, "sy-daily to finish after the crash")
    finally:
        system.stop()
    assert rows() == dict(want), f"after a crash in the middle of a batch: {rows()}, want {dict(want)}"


def test_daily_consumer_catches_up(run):
    f = h.facts()["sx05"]
    pos = _positions()
    lag = {p: o - pos.get(p, 0) for p, o in h.end_offsets(TOPIC).items()}
    assert all(v <= 0 for v in lag.values()), f"store-daily is behind: {lag}"
    letters = h.read_all(DLQ) if h.topic_exists(DLQ) else []
    origins = sorted((dict((k, (v or b"").decode()) for k, v in hs).get("sy-reason"),
                      int(dict((k, (v or b"").decode()) for k, v in hs).get("sy-origin-offset", -1))) for *_, hs, _ in letters)
    want = sorted(("undecodable", o) for o in f["truncated_offsets"])
    assert origins == want, f"dlq.store-daily holds {origins}; want the three cut-short receipts as undecodable {want}"
    paused = h.query("SELECT paused FROM sy.service_state WHERE service = 'sy-daily'")
    assert not paused or paused[0][0] is False, "sy-daily is still paused (streamctl status)"


def test_export_matches_repaired_days(run):
    truth = defaultdict(lambda: defaultdict(int))
    for r in _facts():
        if "2026-11-20" <= r["day"] <= "2026-11-29":
            truth[r["day"]][r["currency"]] += int(r["truth_gross"])
    rows = h.query("SELECT DISTINCT ON (day) day, daily_gross FROM sy.finance_export_runs WHERE day BETWEEN '2026-11-20' AND '2026-11-29' "
                   "ORDER BY day, run_at DESC, run_id DESC")
    got = {r[0].isoformat(): {k: int(v) for k, v in (r[1] or {}).items()} for r in rows}
    wrong = [(d, got.get(d), dict(w)) for d, w in sorted(truth.items()) if got.get(d) != dict(w)]
    assert not wrong, f"finance's latest export of {len(wrong)} repaired day(s) differs from the totals (day, export, truth): {wrong[:4]}"


def test_verify_passes():
    h.check_verify(h.need(ENV)["rel"])
