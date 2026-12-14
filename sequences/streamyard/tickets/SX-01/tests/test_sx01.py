"""SX-01: the orders contract gains scheduled delivery, a promised window, loyalty ids and
promotions (in place of the coupon code). Checks: docs/design/streamyard/tickets/SX-01.md."""

import csv
import datetime as dt
import random
import uuid
from pathlib import Path

import pytest

import sy_helpers as h
import compose_grader as cg

SUBJECT = "orders.v2-value"
STORES = {"209": "GBP", "211": "GBP", "254": "EUR", "305": "EUR"}
DAY = dt.date(2027, 2, 10)


def _snapshot(data: dict) -> None:
    """Before the upgrade: 500 production orders as the previous release holds them."""
    rows = h.query("SELECT order_id, store_id, placed_at, currency, gross_minor, fulfilment, delivery_speed, coupon_code, "
                   "customer_id, status FROM sy.orders WHERE source = 'avro' ORDER BY md5(order_id) LIMIT 500")
    lines = h.query("SELECT l.order_id, l.line_no, l.sku, l.qty, l.unit_price_minor, l.line_total_minor FROM sy.order_lines l "
                    "WHERE l.order_id = ANY(%s) ORDER BY 1, 2", ([r[0] for r in rows],))
    by = {}
    for l in lines:
        by.setdefault(l[0], []).append([l[1], l[2], l[3], l[4], l[5]])
    data["production"] = [{"order_id": r[0], "store_id": r[1], "placed_at": h.ts(r[2]).isoformat(), "currency": r[3],
                           "gross_minor": r[4], "fulfilment": r[5], "delivery_speed": r[6], "coupon_code": r[7],
                           "customer_id": r[8], "status": r[9], "lines": by.get(r[0], [])} for r in rows]


ENV = h.start(before_upgrade=_snapshot)


def _lines(rng: random.Random, n: int) -> tuple[list, int]:
    out, total = [], 0
    for _ in range(n):
        unit, qty = rng.randint(99, 4999), rng.randint(1, 3)
        out.append({"sku": f"SKU-{rng.randint(10000, 99999)}", "qty": qty, "unit_price_minor": unit, "line_total_minor": unit * qty})
        total += unit * qty
    return out, total


def _orders(rng: random.Random) -> list[dict]:
    """40 orders written with v4 and 40 with v6, with what they must land as."""
    out = []
    base = dt.datetime(DAY.year, DAY.month, DAY.day, 11, 0, tzinfo=h.UTC)
    for i in range(80):
        store = list(STORES)[i % len(STORES)]
        lines, total = _lines(rng, 1 + i % 3)
        at = base + dt.timedelta(minutes=i, seconds=rng.randint(0, 59))
        o = {"order_id": f"O-G{uuid.uuid4().hex[:10]}", "store_id": store, "occurred_at": at, "currency": STORES[store],
             "total_minor": total, "lines": lines, "fulfilment": ["HOME_DELIVERY", "STORE_PICKUP", "LOCKER", "OTHER"][i % 4],
             "coupon_code": None, "customer_id": f"C-{rng.randint(1000000, 9999999)}",
             "delivery_speed": ["STANDARD", "EXPRESS"][i % 2],
             "source": {"device_type": "WEB", "device_id": "web", "firmware": None}}
        want = {"delivery_speed": o["delivery_speed"], "promised_start": None, "promised_end": None, "loyalty_id": None,
                "promotions": []}
        if i < 40:
            o["writer"] = 4
            if i % 4 == 0:
                o["coupon_code"] = f"CPN{i:02d}"
                want["promotions"] = [(o["coupon_code"], 0)]
        else:
            o["writer"] = 6
            o.update({"promised_window": None, "loyalty_id": None, "promotions": []})
            if i % 4 == 1:
                o["delivery_speed"] = want["delivery_speed"] = "SCHEDULED"
            if i % 3 == 0:
                start = at + dt.timedelta(days=1, hours=2)
                o["promised_window"] = {"start": start, "end": start + dt.timedelta(hours=2)}
                want["promised_start"], want["promised_end"] = start, start + dt.timedelta(hours=2)
            if i % 2 == 0:
                o["loyalty_id"] = want["loyalty_id"] = f"L-{rng.randint(100000, 999999)}"
            n = [0, 1, 2][i % 3]
            promos = [{"code": f"P{i}-{k}", "amount_minor": rng.randint(50, 500)} for k in range(n)]
            o["promotions"] = promos
            want["promotions"] = sorted((p["code"], p["amount_minor"]) for p in promos)
        o["want"] = want
        out.append(o)
    return out


@pytest.fixture(scope="module")
def run():
    env = h.need(ENV)
    rel = env["rel"]
    ns = h.fresh_namespace()
    h.create_topic(f"{ns}.orders.v2", 6)
    h.create_topic(f"{ns}.dlq.orders-sink", 1)
    system = h.System(rel, namespace=ns)
    api = h.System(rel)
    try:
        ids = {4: h.schema_id(SUBJECT, 4)}
        try:
            ids[6] = h.schema_id(SUBJECT, 6)
        except AssertionError:
            ids[6] = None
        orders = _orders(random.Random(20270210))
        records = []
        for o in orders:
            if ids[o["writer"]] is None:
                continue
            datum = {k: v for k, v in o.items() if k not in ("writer", "want")}
            records.append((h.partition_of(o["store_id"], 6), o["store_id"].encode(), h.encode(ids[o["writer"]], datum)))
        h.produce(f"{ns}.orders.v2", records)
        system.start("sy-orders")
        api.start("sy-api")
        ends = h.end_offsets(f"{ns}.orders.v2")
        group = f"{ns}.orders-sink"
        system.wait(lambda: all(h.committed(group, f"{ns}.orders.v2").get(p, -1) >= o for p, o in ends.items() if o > 0),
                    90, "sy-orders to land the grader's orders")
        h.wait_api()
        yield {"rel": rel, "orders": orders, "ids": ids, "system": system}
    finally:
        system.stop()
        api.stop()


def _landed(order_ids):
    rows = h.query("SELECT order_id, store_id, placed_at, currency, gross_minor, fulfilment, delivery_speed, promised_start, "
                   "promised_end, loyalty_id FROM sy.orders WHERE order_id = ANY(%s)", (order_ids,))
    lines = h.query("SELECT order_id, line_no, sku, qty, unit_price_minor, line_total_minor FROM sy.order_lines "
                    "WHERE order_id = ANY(%s) ORDER BY 1, 2", (order_ids,))
    promos = h.query("SELECT order_id, code, amount_minor FROM sy.order_promotions WHERE order_id = ANY(%s) ORDER BY 1, 2",
                     (order_ids,), tables=("order_promotions",))
    by_lines, by_promos = {}, {}
    for l in lines:
        by_lines.setdefault(l[0], []).append(tuple(l[2:]))
    for p in promos:
        by_promos.setdefault(p[0], []).append((p[1], p[2]))
    return {r[0]: r for r in rows}, by_lines, by_promos


def test_mixed_versions_land_exactly(run):
    assert run["ids"][6] is not None, "orders.v2-value has no version 6 in the registry after the release"
    orders = run["orders"]
    rows, lines, promos = _landed([o["order_id"] for o in orders])
    problems = []
    for o in orders:
        r = rows.get(o["order_id"])
        if r is None:
            problems.append(f"{o['order_id']} (v{o['writer']}) did not land")
            continue
        w = o["want"]
        got = {"store_id": r[1], "placed_at": h.ts(r[2]), "currency": r[3], "gross_minor": r[4], "fulfilment": r[5],
               "delivery_speed": r[6], "promised_start": r[7] and h.ts(r[7]), "promised_end": r[8] and h.ts(r[8]),
               "loyalty_id": r[9]}
        exp = {"store_id": o["store_id"], "placed_at": o["occurred_at"].replace(microsecond=0), "currency": o["currency"],
               "gross_minor": o["total_minor"], "fulfilment": o["fulfilment"], "delivery_speed": w["delivery_speed"],
               "promised_start": w["promised_start"], "promised_end": w["promised_end"], "loyalty_id": w["loyalty_id"]}
        for k in exp:
            if got[k] != exp[k]:
                problems.append(f"{o['order_id']} (v{o['writer']}) {k}: {got[k]!r}, want {exp[k]!r}")
        want_lines = [(l["sku"], l["qty"], l["unit_price_minor"], l["line_total_minor"]) for l in o["lines"]]
        if lines.get(o["order_id"], []) != want_lines:
            problems.append(f"{o['order_id']}: lines {lines.get(o['order_id'])}, want {want_lines}")
        if sorted(promos.get(o["order_id"], [])) != sorted(w["promotions"]):
            problems.append(f"{o['order_id']} (v{o['writer']}): order_promotions {promos.get(o['order_id'], [])}, want {w['promotions']}")
    assert not problems, f"{len(problems)} problem(s): " + "; ".join(problems[:12])


def test_registry_has_both_versions(run):
    versions = {v["version"]: v for v in h.subject_versions(SUBJECT)}
    assert 5 in versions and 6 in versions, f"{SUBJECT} has versions {sorted(versions)}, want 5 and 6 registered"
    assert h.compatibility(SUBJECT) == "FULL", f"{SUBJECT} is {h.compatibility(SUBJECT)}, not FULL"
    import json
    v6 = json.loads(versions[6]["schema"])
    fields = {f["name"]: f for f in v6["fields"]}
    for name in ("promised_window", "loyalty_id", "promotions", "coupon_code"):
        assert name in fields, f"version 6 has no field {name}"
    speed = fields["delivery_speed"]["type"]
    assert "SCHEDULED" in speed["symbols"], "version 6's delivery_speed has no SCHEDULED"
    tree = Path(run["rel"]["tree"])
    for v in (5, 6):
        assert (tree / "schemas" / SUBJECT / f"v{v}.avsc").is_file(), f"schemas/{SUBJECT}/v{v}.avsc is missing"


def test_old_coupon_becomes_promotion(run):
    coupons = [o for o in run["orders"] if o["writer"] == 4 and o["coupon_code"]]
    _, _, promos = _landed([o["order_id"] for o in coupons])
    wrong = [(o["order_id"], promos.get(o["order_id"])) for o in coupons if promos.get(o["order_id"]) != [(o["coupon_code"], 0)]]
    assert not wrong, f"v4 orders' coupons are not one-element promotions with amount 0: {wrong[:5]}"


def test_api_returns_new_fields(run):
    problems = []
    for o in [x for x in run["orders"] if x["writer"] == 6][:20] + [x for x in run["orders"] if x["coupon_code"]][:3]:
        code, body = h.api_get(f"/v1/orders/{o['order_id']}")
        if code != 200:
            problems.append(f"{o['order_id']}: HTTP {code}")
            continue
        got = body.get("order", body)
        w = o["want"]
        promos = sorted((p.get("code"), p.get("amount_minor")) for p in (got.get("promotions") or []))
        if promos != sorted(w["promotions"]):
            problems.append(f"{o['order_id']}: promotions {promos}, want {w['promotions']}")
        for k in ("promised_start", "promised_end"):
            g = got.get(k)
            if (g and h.ts(g)) != w[k]:
                problems.append(f"{o['order_id']}: {k} {g!r}, want {w[k]}")
        if got.get("loyalty_id") != w["loyalty_id"]:
            problems.append(f"{o['order_id']}: loyalty_id {got.get('loyalty_id')!r}, want {w['loyalty_id']!r}")
        for k in ("promised_start", "promised_end", "loyalty_id", "promotions"):
            if k not in got:
                problems.append(f"{o['order_id']}: no {k} in the response")
    assert not problems, "; ".join(problems[:10])


def test_finance_export_has_promotions_total(run):
    rel = run["rel"]
    out = cg.scratch()
    binary = Path(rel["tree"]) / "build" / "sy-finance-export"
    code, output = cg.run_repo(str(binary), "--day", DAY.isoformat(), tree=Path(rel["tree"]),
                               env={**h.go_env(), "SY_EXPORT_DIR": str(out), "SY_REPO": rel["tree"]}, timeout=300)
    assert code == 0, f"the export of {DAY} failed: {output[-2000:]}"
    files = sorted(out.rglob("*.csv"))
    assert files, f"the export wrote no file under SY_EXPORT_DIR ({output[-500:]})"
    rows = list(csv.reader(files[-1].read_text().splitlines()))
    header = None
    got = {}
    for row in rows:
        if row[:2] == ["section", "orders"]:
            header = "next"
            continue
        if header == "next":
            header = row
            continue
        if row and row[0] == "section":
            header = None
        elif isinstance(header, list) and row:
            got[row[0]] = dict(zip(header, row))
    assert isinstance(header, (list, type(None))), "no orders section"
    want = {o["order_id"]: sum(a for _, a in o["want"]["promotions"]) for o in run["orders"]}
    missing = [i for i in want if i not in got]
    assert not missing, f"{len(missing)} of the day's orders are not in the export: {missing[:5]}"
    sample = next(iter(got.values()))
    assert "promotions_minor" in sample, f"the orders section has no promotions_minor column: {list(sample)}"
    assert "coupon" not in sample, "the orders section still has the coupon column"
    wrong = [(i, got[i]["promotions_minor"], w) for i, w in want.items() if str(w) != got[i]["promotions_minor"]]
    assert not wrong, f"promotions_minor differs from the orders' promotions: {wrong[:6]}"


def test_production_orders_unchanged(run):
    snapshot = run["rel"]["data"].get("production") or []
    assert len(snapshot) == 500, "the grader's snapshot of production orders is incomplete"
    changed = []
    for want in snapshot:
        code, body = h.api_get(f"/v1/orders/{want['order_id']}")
        if code != 200:
            changed.append(f"{want['order_id']}: HTTP {code}")
            continue
        got = body.get("order", body)
        for k in ("store_id", "currency", "gross_minor", "fulfilment", "delivery_speed", "coupon_code", "customer_id", "status"):
            if got.get(k) != want[k]:
                changed.append(f"{want['order_id']} {k}: {got.get(k)!r}, was {want[k]!r}")
        if h.ts(got.get("placed_at")) != h.ts(want["placed_at"]):
            changed.append(f"{want['order_id']} placed_at: {got.get('placed_at')}, was {want['placed_at']}")
        got_lines = [[l.get("line_no"), l.get("sku"), l.get("qty"), l.get("unit_price_minor"), l.get("line_total_minor")]
                     for l in got.get("lines") or []]
        if got_lines != want["lines"]:
            changed.append(f"{want['order_id']}: lines changed")
    assert not changed, f"{len(changed)} production order(s) read back differently: " + "; ".join(changed[:8])


def test_verify_passes(run):
    h.check_verify(run["rel"])
