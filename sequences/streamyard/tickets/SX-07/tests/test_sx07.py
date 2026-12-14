"""SX-07: per-minute order totals per store by the minute each sale happened, from 18 November; late
sales dead-lettered. Checks: docs/design/streamyard/tickets/SX-07.md."""

import datetime as dt
import uuid

import pytest

import sy_helpers as h

GROUP = "order-minutes"
DLQ = "dlq.order-minutes"
START = dt.datetime(2026, 11, 18, tzinfo=h.UTC)

ENV = h.start()


@pytest.fixture(scope="module")
def started():
    state: dict = {}
    system = None
    try:
        rel = h.need(ENV)["rel"]
        system = h.System(rel)
        state.update(rel=rel, system=system)
        system.start("sy-minutes", "sy-minutes.1")
        system.start("sy-api", "sy-api.1")
        ends = h.end_offsets("orders.v2")
        system.wait(lambda: all(h.committed(GROUP, "orders.v2").get(p, -1) >= o for p, o in ends.items() if o > 0), 240,
                    "sy-minutes to reach the end of orders.v2")
        h.wait_api()
        state["table"] = {(r[0], h.ts(r[1])): (r[2], r[3]) for r in h.query(
            "SELECT store_id, minute, orders, gross_minor FROM sy.order_minute_totals", tables=("order_minute_totals",))}
    except (Exception, pytest.fail.Exception) as exc:  # noqa: BLE001
        state["error"] = exc
    yield state
    if system is not None:
        system.stop()


@pytest.fixture
def run(started):
    return h.need(started)


def _truth() -> dict:
    return {(r["store_id"], h.ts(r["minute"])): (int(r["orders"]), int(r["gross_minor"])) for r in h.facts_csv("minutes.csv.gz")}


def _diff(truth: dict, table: dict, keep=lambda k: True) -> list:
    keys = {k for k in set(truth) | set(table) if keep(k) and k[1] >= START}
    return sorted((k[0], k[1].isoformat(), table.get(k), truth.get(k)) for k in keys if table.get(k) != truth.get(k))


def test_minute_totals_exact(run):
    wrong = _diff(_truth(), run["table"])
    assert not wrong, f"{len(wrong)} store-minute(s) differ (store, minute, table, truth): {wrong[:8]}"


def test_store_303_anchor(run):
    got = run["table"].get(("303", dt.datetime(2026, 11, 25, 9, 5, tzinfo=h.UTC)))
    assert got and got[1] == 191240, f"store 303, 2026-11-25 09:05 UTC: {got}; want gross 191240 (EUR 1,912.40)"


def test_minute_totals_after_firmware_update(run):
    updated = {"301": dt.datetime(2026, 11, 26, 2, tzinfo=h.UTC), "302": dt.datetime(2026, 11, 26, 2, tzinfo=h.UTC),
               "303": dt.datetime(2026, 11, 27, 2, tzinfo=h.UTC), "304": dt.datetime(2026, 11, 27, 2, tzinfo=h.UTC),
               "351": dt.datetime(2026, 11, 27, 2, tzinfo=h.UTC), "352": dt.datetime(2026, 11, 27, 2, tzinfo=h.UTC)}
    wrong = _diff(_truth(), run["table"], lambda k: k[0] in updated and k[1] >= updated[k[0]])
    assert not wrong, f"{len(wrong)} store-minute(s) differ after the stores' kiosk update: {wrong[:8]}"


def test_only_true_late_sales_dead_lettered(run):
    f = h.facts()["sx07"]
    letters = h.read_all(DLQ) if h.topic_exists(DLQ) else []
    by_reason = {}
    origins = {}
    for _, off, key, value, hs, _ in letters:
        hd = {k: (v or b"").decode() for k, v in hs}
        by_reason[hd.get("sy-reason")] = by_reason.get(hd.get("sy-reason"), 0) + 1
        origins.setdefault(hd.get("sy-reason"), set()).add((int(hd.get("sy-origin-partition", -1)), int(hd.get("sy-origin-offset", -1))))
    assert by_reason.get("late", 0) == f["late"] and by_reason.get("undecodable", 0) == len(f["undecodable"]), \
        f"dlq.order-minutes holds {by_reason}; want {f['late']} late and {len(f['undecodable'])} undecodable"
    want_late = {tuple(x) for x in f["late_offsets"]}
    assert origins.get("late") == want_late, "the late letters are not the sales of store 205's till outage"
    assert origins.get("undecodable") == {tuple(x) for x in f["undecodable"]}
    sample = next((hs for *_, hs, _ in letters), [])
    hd = {k for k, _ in sample}
    for k in ("sy-origin-topic", "sy-origin-partition", "sy-origin-offset", "sy-reason", "sy-error", "sy-consumer", "sy-dead-at"):
        assert k in hd, f"a letter has no {k} header"


def test_no_minutes_before_18_november(run):
    early = sorted(k for k in run["table"] if k[1] < START)
    assert not early, f"{len(early)} minute(s) before 18 November, from {early[0][1]}" if early else ""


def _orders(ns: str, specs: list[tuple]) -> list[dict]:
    """Fresh orders (store, occurred_at, total) produced to partition 0 of a namespace's orders.v2."""
    sid = h.latest_id("orders.v2-value")
    out, recs = [], []
    for store, at, total in specs:
        o = {"order_id": f"O-G{uuid.uuid4().hex[:10]}", "store_id": store, "occurred_at": at, "currency": "GBP", "total_minor": total,
             "lines": [{"sku": "SKU-70000", "qty": 1, "unit_price_minor": total, "line_total_minor": total}], "fulfilment": "OTHER",
             "coupon_code": None, "customer_id": None, "delivery_speed": "STANDARD",
             "source": {"device_type": "TILL", "device_id": f"T{store}-01", "firmware": None}}
        out.append(o)
        recs.append((0, store.encode(), h.encode(sid, o)))
    h.produce(f"{ns}.orders.v2", recs)
    return out


def test_fresh_late_record(run):
    ns = h.fresh_namespace()
    h.create_topic(f"{ns}.orders.v2", 1)
    h.create_topic(f"{ns}.{DLQ}", 1)
    t = dt.datetime(2027, 7, 1, 10, 0, 10, tzinfo=h.UTC)
    orders = _orders(ns, [("209", t, 1000), ("209", t + dt.timedelta(minutes=10), 2000),
                          ("209", t + dt.timedelta(minutes=5), 4000), ("209", t + dt.timedelta(minutes=8, seconds=30), 8000)])
    system = h.System(run["rel"], namespace=ns)
    system.start("sy-minutes")
    try:
        system.wait(lambda: h.committed(f"{ns}.{GROUP}", f"{ns}.orders.v2").get(0, -1) >= 4, 60, "sy-minutes to take the fresh orders")
    finally:
        system.stop()
    rows = {h.ts(r[0]): r[1] for r in h.query("SELECT minute, gross_minor FROM sy.order_minute_totals WHERE store_id = '209' "
                                              "AND minute >= %s AND minute < %s", (t - dt.timedelta(minutes=1), t + dt.timedelta(hours=1)),
                                              tables=("order_minute_totals",))}
    want = {dt.datetime(2027, 7, 1, 10, 0, tzinfo=h.UTC): 1000, dt.datetime(2027, 7, 1, 10, 10, tzinfo=h.UTC): 2000,
            dt.datetime(2027, 7, 1, 10, 8, tzinfo=h.UTC): 8000}
    assert rows == want, f"minutes {rows}; want {want} (a sale 5 min behind its partition's watermark is late, 90 s behind counts)"
    letters = h.read_all(f"{ns}.{DLQ}")
    reasons = [dict((k, (v or b"").decode()) for k, v in hs).get("sy-reason") for *_, hs, _ in letters]
    assert reasons == ["late"], f"the fresh namespace's dead letters: {reasons}"


def test_crash_mid_batch_exact(run):
    ns = h.fresh_namespace()
    h.create_topic(f"{ns}.orders.v2", 1)
    h.create_topic(f"{ns}.{DLQ}", 1)
    t = dt.datetime(2027, 7, 2, 9, 0, tzinfo=h.UTC)
    specs = [("212", t + dt.timedelta(seconds=7 * i), 100 + i) for i in range(1500)]
    _orders(ns, specs)
    want = {}
    for store, at, total in specs:
        m = at.replace(second=0)
        w = want.setdefault(m, [0, 0])
        w[0] += 1
        w[1] += total
    system = h.System(run["rel"], namespace=ns)

    def rows():
        return {h.ts(r[0]): [r[1], r[2]] for r in h.query(
            "SELECT minute, orders, gross_minor FROM sy.order_minute_totals WHERE store_id = '212' AND minute >= %s AND minute < %s",
            (t, t + dt.timedelta(hours=4)), tables=("order_minute_totals",))}
    system.start("sy-minutes", "a")
    system.wait(lambda: len(rows()) > 0, 60, "sy-minutes to write its first totals", interval=0.02)
    system.kill("a")
    system.start("sy-minutes", "b")
    try:
        system.wait(lambda: h.committed(f"{ns}.{GROUP}", f"{ns}.orders.v2").get(0, -1) >= 1500, 90, "sy-minutes to finish after the crash")
    finally:
        system.stop()
    got = rows()
    wrong = sorted((m.isoformat(), got.get(m), w) for m, w in want.items() if got.get(m) != w)
    assert not wrong, f"after a crash in the middle of a batch, {len(wrong)} minute(s) differ (minute, table, want): {wrong[:5]}"


def test_api_serves_minutes(run):
    code, body = h.api_get("/v1/stores/303/minutes?from=2026-11-25T09:00:00Z&to=2026-11-25T09:10:00Z")
    assert code == 200, f"GET /v1/stores/303/minutes: HTTP {code}"
    got = {h.ts(m["minute"]): m.get("gross_minor") for m in body.get("minutes") or []}
    want = {k[1]: v[1] for k, v in run["table"].items() if k[0] == "303" and
            dt.datetime(2026, 11, 25, 9, tzinfo=h.UTC) <= k[1] < dt.datetime(2026, 11, 25, 9, 10, tzinfo=h.UTC)}
    assert got == want and want, f"the API's minutes {got}, the table's {want}"


def test_verify_passes():
    h.check_verify(h.need(ENV)["rel"])
