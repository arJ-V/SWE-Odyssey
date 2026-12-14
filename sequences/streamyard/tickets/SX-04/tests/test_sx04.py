"""SX-04: the kiosk JSON path retired: what orders-json-sink had not consumed lands, the topic and
its group go, store-daily keeps running, the dead letters stay. Checks:
docs/design/streamyard/tickets/SX-04.md."""

import datetime as dt
import random
import re
import uuid
from pathlib import Path

import pytest

import sy_helpers as h
import compose_grader as cg

ENV = h.start()


@pytest.fixture(scope="module")
def started():
    state: dict = {}
    system = None
    try:
        rel = h.need(ENV)["rel"]
        system = h.System(rel)
        state.update(rel=rel, system=system)
        system.start("sy-api", "sy-api.1")
        h.wait_api()
    except (Exception, pytest.fail.Exception) as exc:  # noqa: BLE001
        state["error"] = exc
    yield state
    if system is not None:
        system.stop()


@pytest.fixture
def run(started):
    return h.need(started)


def _lines(text: str) -> list[tuple]:
    out = []
    for part in text.split(";"):
        sku, qty, unit, total = part.split(":")
        out.append((sku, int(qty), int(unit), int(total)))
    return out


def test_backlog_orders_land(run):
    placed = h.facts()["sx04"]["placed"]
    ids = [p["order_id"] for p in placed]
    rows = {r[0]: r for r in h.query("SELECT order_id, store_id, placed_at, currency, gross_minor, status, source FROM sy.orders "
                                     "WHERE order_id = ANY(%s)", (ids,))}
    lines = {}
    for l in h.query("SELECT order_id, sku, qty, unit_price_minor, line_total_minor FROM sy.order_lines WHERE order_id = ANY(%s) "
                     "ORDER BY order_id, line_no", (ids,)):
        lines.setdefault(l[0], []).append(tuple(l[1:]))
    problems = []
    for p in placed:
        r = rows.get(p["order_id"])
        if r is None:
            problems.append(f"{p['order_id']} missing")
            continue
        if (r[1], h.ts(r[2]), r[3], r[4], r[5]) != (p["store_id"], h.ts(p["placed_at"]), p["currency"], p["gross_minor"], "placed"):
            problems.append(f"{p['order_id']}: {r[1:6]}, want {p['store_id'], p['placed_at'], p['currency'], p['gross_minor'], 'placed'}")
        if lines.get(p["order_id"]) != _lines(p["lines"]):
            problems.append(f"{p['order_id']}: lines {lines.get(p['order_id'])}, want {_lines(p['lines'])}")
    assert not problems, f"{len(problems)} of the {len(placed)} kiosk orders left on orders.json did not land as sent: " + \
        "; ".join(problems[:8])


def test_drained_cancellations_applied(run):
    cancelled = h.facts()["sx04"]["cancelled"]
    ids = [c["order_id"] for c in cancelled]
    rows = {r[0]: r for r in h.query("SELECT order_id, status, cancelled_at FROM sy.orders WHERE order_id = ANY(%s)", (ids,))}
    wrong = [(c["order_id"], rows.get(c["order_id"], [None, None])[1]) for c in cancelled
             if rows.get(c["order_id"], [None, None])[1] != "cancelled"]
    assert not wrong, f"{len(wrong)} of the {len(ids)} cancellations left on orders.json were not applied: {wrong[:8]}"
    late = [c["order_id"] for c in cancelled if rows[c["order_id"]][2] is None or h.ts(rows[c["order_id"]][2]) != h.ts(c["cancelled_at"])]
    assert not late, f"cancelled_at differs from the kiosk's cancellation time for {late[:5]}"


def test_topic_and_group_gone(run):
    assert not h.topic_exists("orders.json"), "orders.json still exists after the release"
    groups = {g.group_id for g in h.admin().list_consumer_groups().result(timeout=30).valid}
    assert "orders-json-sink" not in groups, "the group orders-json-sink still exists"
    steps = h.query("SELECT name, kind FROM sy.ops_applied WHERE number > 41 ORDER BY number")
    assert any(k == "topic.delete" for _, k in steps), f"no ops step of this release deleted the topic: {steps}"


def test_store_daily_keeps_running(run):
    """After the upgrade, sy-daily (in a fresh namespace) takes 200 fresh orders into the daily totals."""
    rel = run["rel"]
    ns = h.fresh_namespace()
    topic = f"{ns}.orders.v2"
    h.create_topic(topic, 6)
    sid = h.latest_id("orders.v2-value")
    rng = random.Random(20270505)
    day = dt.date(2027, 5, 5)
    stores = {"201": "GBP", "212": "GBP", "253": "EUR", "302": "EUR", "354": "EUR"}
    want, records = {}, []
    for i in range(200):
        store = list(stores)[i % 5]
        unit, qty = rng.randint(100, 3000), rng.randint(1, 2)
        at = dt.datetime(day.year, day.month, day.day, 12, 0, tzinfo=h.UTC) + dt.timedelta(seconds=i * 7)
        o = {"order_id": f"O-G{uuid.uuid4().hex[:10]}", "store_id": store, "occurred_at": at, "currency": stores[store],
             "total_minor": unit * qty, "lines": [{"sku": "SKU-50000", "qty": qty, "unit_price_minor": unit, "line_total_minor": unit * qty}],
             "fulfilment": "OTHER", "coupon_code": None, "customer_id": None, "delivery_speed": "STANDARD",
             "source": {"device_type": "TILL", "device_id": f"T{store}-01", "firmware": None}}
        records.append((h.partition_of(store, 6), store.encode(), h.encode(sid, o)))
        w = want.setdefault(store, [0, 0])
        w[0] += 1
        w[1] += unit * qty
    h.produce(topic, records)
    system = h.System(rel, namespace=ns)
    system.start("sy-daily")
    try:
        ends = h.end_offsets(topic)
        system.wait(lambda: all(h.committed(f"{ns}.store-daily", topic).get(p, -1) >= o for p, o in ends.items() if o > 0), 90,
                    "sy-daily to take the fresh orders")
    finally:
        system.stop()
    rows = {r[0]: [r[1], r[2]] for r in h.query("SELECT store_id, orders, gross_minor FROM sy.store_daily_totals WHERE day = %s",
                                                 (day,))}
    assert rows == want, f"store_daily_totals for {day}: {rows}, want {want}"


def test_kiosk_dead_letters_kept(run):
    rel = run["rel"]
    want = h.facts()["sx04"]["json_letters"]
    assert h.topic_exists("dlq.orders-json-sink"), "dlq.orders-json-sink was deleted"
    import yaml
    reg = yaml.safe_load((Path(rel["tree"]) / "deploy" / "dlq.yaml").read_text()) or {}
    assert any(t.get("group") == "orders-json-sink" for t in reg.get("topics") or []), \
        "dlq.orders-json-sink is no longer in deploy/dlq.yaml (sy-audit stops listing it)"
    code, out = h.streamctl(rel, "inspect-dlq", "orders-json-sink")
    assert code == 0 and f"{want} letters" in out, f"streamctl inspect-dlq orders-json-sink: {out[-800:]}"
    code, body = h.api_get("/v1/dead-letters?group=orders-json-sink&limit=100")
    assert code == 200 and len(body.get("dead_letters") or []) == want, f"the API lists {len(body.get('dead_letters') or [])} letters"


def test_no_kiosk_json_code_path(run):
    tree = cg.repo()
    problems = []
    for path in sorted(tree.rglob("*.go")):
        rel = path.relative_to(tree).as_posix()
        if not rel.startswith(("cmd/", "internal/", "pkg/")) or rel.startswith("internal/ops/") or rel.endswith("_test.go"):
            continue
        text = path.read_text(errors="replace")
        if re.search(r'"orders\.json"', text):
            problems.append(f"{rel} names orders.json")
        if re.search(r'"streamyard/internal/kiosk"', text):
            problems.append(f"{rel} imports internal/kiosk")
        if rel.startswith("pkg/codec/") and re.search(r"(?i)kiosk", text):
            problems.append(f"{rel}: the orders decoder still reads kiosk JSON")
    for d in ("cmd/sy-kiosk-json", "internal/kiosk"):
        if (tree / d).exists() and any((tree / d).rglob("*.go")):
            problems.append(f"{d} still exists")
    import yaml
    svcs = yaml.safe_load((tree / "deploy" / "services.yaml").read_text()) or {}
    for s in svcs.get("services") or []:
        if "orders.json" in (s.get("topics") or []):
            problems.append(f"deploy/services.yaml: {s.get('name')} still reads orders.json")
    assert not problems, "; ".join(problems[:10])


def test_inspect_reports_non_avro(run):
    rel = run["rel"]
    ns = h.fresh_namespace()
    h.create_topic(f"{ns}.orders.v2", 6)
    h.produce(f"{ns}.orders.v2", [(0, b"201", b'{"type":"placed","order_id":"O-X"}')])
    tool = Path(rel["tree"]) / "build" / "streamctl"
    code, out = cg.run_repo(str(tool), "--repo", rel["tree"], "inspect", "orders.v2", "--partition", "0", "--decode", tree=Path(rel["tree"]),
                            env={**h.go_env(), "SY_NAMESPACE": ns}, timeout=120)
    assert code == 0 and "not Avro (no magic byte)" in out, f"streamctl inspect of a JSON record: {out[-800:]}"


def test_verify_passes(run):
    h.check_verify(run["rel"])
