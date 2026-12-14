"""SX-05: the partition stuck since Saturday flows again: the courier partner's orders land as the
till recorded them, the three receipts cut short in transmission (and only they) go to the dead
letters, and nothing unreadable holds a partition again. Checks:
docs/design/streamyard/tickets/SX-05.md."""

import datetime as dt
import json
import random
import struct
import time
import uuid

import pytest

import sy_helpers as h

SUBJECT = "orders.v2-value"
DLQ = "dlq.orders-sink"


def _before(data: dict) -> None:
    """The dead letters orders-sink held before the release."""
    data["old_letters"] = [[p, o, (k or b"").hex(), (v or b"").hex(), [[a, (b or b"").hex()] for a, b in hs]]
                           for p, o, k, v, hs, _ in h.read_all(DLQ)]


ENV = h.start(before_upgrade=_before)


@pytest.fixture(scope="module")
def started():
    state: dict = {}
    system = None
    try:
        rel = h.need(ENV)["rel"]
        system = h.System(rel)
        state.update(rel=rel, system=system)
        system.start("sy-orders", "sy-orders.1")
        state["ends"] = ends = h.end_offsets("orders.v2")
        system.wait(lambda: all(h.committed("orders-sink", "orders.v2").get(p, -1) >= o for p, o in ends.items() if o > 0), 120,
                    "sy-orders to reach the end of orders.v2")
    except (Exception, pytest.fail.Exception) as exc:  # noqa: BLE001
        state["error"] = exc
    yield state
    if system is not None:
        system.stop()


@pytest.fixture
def run(started):
    return h.need(started)


def _lines(text: str) -> list[tuple]:
    return [tuple([p.split(":")[0]] + [int(x) for x in p.split(":")[1:]]) for p in text.split(";")]


def test_stalled_orders_land(run):
    behind = [b for b in h.facts()["sx05"]["behind"] if not b["invalid"]]
    ids = [b["order_id"] for b in behind]
    rows = {r[0]: r for r in h.query("SELECT order_id, store_id, gross_minor FROM sy.orders WHERE order_id = ANY(%s)", (ids,))}
    lines = {}
    for l in h.query("SELECT order_id, sku, qty, unit_price_minor, line_total_minor FROM sy.order_lines WHERE order_id = ANY(%s) "
                     "ORDER BY order_id, line_no", (ids,)):
        lines.setdefault(l[0], []).append(tuple(l[1:]))
    missing = [b["order_id"] for b in behind if b["order_id"] not in rows]
    assert not missing, f"{len(missing)} of the {len(behind)} orders behind the stall did not land, e.g. {missing[:6]}"
    wrong = [b["order_id"] for b in behind if rows[b["order_id"]][2] != b["gross_minor"] or lines.get(b["order_id"]) != _lines(b["lines"])]
    assert not wrong, f"{len(wrong)} orders landed with the wrong total or lines: {wrong[:6]}"


def test_orders_land_as_recorded(run):
    courier = h.facts()["sx05"]["partner_courier"]
    assert "O-93310" in courier
    rows = dict(h.query("SELECT order_id, fulfilment FROM sy.orders WHERE order_id = ANY(%s)", (courier,)))
    wrong = [(i, rows.get(i)) for i in courier if rows.get(i) != "PARTNER_COURIER"]
    assert not wrong, f"{len(wrong)} of the {len(courier)} courier-partner orders do not show PARTNER_COURIER: {wrong[:6]}"


def _new_letters():
    f = h.facts()["sx05"]
    letters = [r for r in h.read_all(DLQ) if r[1] >= f["old_letters"]]
    return letters, f


def test_exactly_three_new_dead_letters(run):
    letters, f = _new_letters()
    origins = sorted((dict((k, (v or b"").decode()) for k, v in hs).get("sy-origin-partition"),
                      dict((k, (v or b"").decode()) for k, v in hs).get("sy-origin-offset")) for _, _, _, _, hs, _ in letters)
    want = sorted((str(f["partition"]), str(o)) for o in f["truncated_offsets"])
    assert len(letters) == 3 and origins == want, \
        f"dlq.orders-sink gained {len(letters)} letter(s) with origins {origins[:8]}; want exactly the three cut-short receipts {want}"


def test_dead_letter_envelope_exact(run):
    letters, f = _new_letters()
    assert letters, "no new dead letters"
    origin = {r[1]: r for r in h.read("orders.v2", {f["partition"]: (min(f["truncated_offsets"]), max(f["truncated_offsets"]) + 1)})}
    problems = []
    for _, off, key, value, hs, _ in letters:
        hd = {k: (v or b"").decode() for k, v in hs}
        o = int(hd.get("sy-origin-offset", "-1"))
        src = origin.get(o)
        if hd.get("sy-origin-topic") != "orders.v2" or hd.get("sy-origin-partition") != str(f["partition"]) or src is None:
            problems.append(f"letter {off}: origin {hd.get('sy-origin-topic')}/{hd.get('sy-origin-partition')}@{o}")
            continue
        if value != src[3] or key != src[2]:
            problems.append(f"letter {off}: key or value differ from the original record")
        if hd.get("sy-reason") != "undecodable":
            problems.append(f"letter {off}: sy-reason {hd.get('sy-reason')!r}")
        if hd.get("sy-consumer") != "sy-orders" or not hd.get("sy-error") or not hd.get("sy-dead-at"):
            problems.append(f"letter {off}: sy-consumer {hd.get('sy-consumer')!r}, sy-error {hd.get('sy-error')!r}, sy-dead-at {hd.get('sy-dead-at')!r}")
    assert not problems, "; ".join(problems)


@pytest.fixture(scope="module")
def api():
    """sy-api alone (the older letters are listed whatever the orders sink does)."""
    state: dict = {}
    system = None
    try:
        state["rel"] = h.need(ENV)["rel"]
        system = h.System(state["rel"])
        system.start("sy-api", "sy-api.2")
        h.wait_api()
    except (Exception, pytest.fail.Exception) as exc:  # noqa: BLE001
        state["error"] = exc
    yield state
    if system is not None:
        system.stop()


def test_existing_dead_letters_untouched(api):
    api = h.need(api)
    before = api["rel"]["data"]["old_letters"]
    now = [[p, o, (k or b"").hex(), (v or b"").hex(), [[a, (b or b"").hex()] for a, b in hs]]
           for p, o, k, v, hs, _ in h.read(DLQ, {0: (0, len(before))})]
    assert now == before, "the dead letters orders-sink held before the release changed"
    code, body = h.api_get("/v1/dead-letters?group=orders-sink&limit=1000")
    listed = {(d["dlq_partition"], d["dlq_offset"]) for d in body.get("dead_letters") or []}
    missing = [(p, o) for p, o, *_ in before if (p, o) not in listed]
    assert code == 200 and not missing, f"older letters no longer listed by the API: {missing[:5]}"


def _order(store: str, at: dt.datetime, writer: int):
    unit = random.randint(100, 2000)
    datum = {"order_id": f"O-G{uuid.uuid4().hex[:10]}", "store_id": store, "occurred_at": at, "currency": "GBP",
             "total_minor": unit, "lines": [{"sku": "SKU-60000", "qty": 1, "unit_price_minor": unit, "line_total_minor": unit}],
             "fulfilment": "OTHER", "coupon_code": None, "customer_id": None, "delivery_speed": "STANDARD",
             "source": {"device_type": "TILL", "device_id": f"T{store}-01", "firmware": None}}
    return datum, h.encode(writer, datum)


def _cut(value: bytes) -> bytes:
    """A record cut short in transmission: the body ends inside the order id."""
    return value[:5 + 1 + 5]


def _fresh(ns: str):
    h.create_topic(f"{ns}.orders.v2", 6)
    h.create_topic(f"{ns}.{DLQ}", 1)
    v4 = h.schema_id(SUBJECT, 4)
    at = dt.datetime(2027, 6, 1, 10, 0, tzinfo=h.UTC)
    a, va = _order("209", at, v4)
    b, vb = _order("209", at + dt.timedelta(minutes=1), v4)
    _, vc = _order("209", at + dt.timedelta(seconds=30), v4)
    return a, va, b, vb, _cut(vc)


def test_fresh_corrupt_record_does_not_block(run):
    ns = h.fresh_namespace()
    a, va, b, vb, bad = _fresh(ns)
    h.produce(f"{ns}.orders.v2", [(0, b"209", va), (0, b"209", bad), (0, b"209", vb)])
    system = h.System(run["rel"], namespace=ns)
    system.start("sy-orders")
    try:
        system.wait(lambda: h.committed(f"{ns}.orders-sink", f"{ns}.orders.v2").get(0, -1) >= 3, 60,
                    "sy-orders to get past a corrupt record")
    finally:
        system.stop()
    landed = {r[0] for r in h.query("SELECT order_id FROM sy.orders WHERE order_id = ANY(%s)", ([a["order_id"], b["order_id"]],))}
    assert landed == {a["order_id"], b["order_id"]}, f"the valid orders around a corrupt one: {landed}"
    letters = h.read_all(f"{ns}.{DLQ}")
    assert len(letters) == 1 and letters[0][3] == bad, f"{len(letters)} letter(s) for one corrupt record"


def test_dlq_before_commit(run):
    ns = h.fresh_namespace()
    a, va, b, vb, bad = _fresh(ns)
    h.produce(f"{ns}.orders.v2", [(0, b"209", bad), (0, b"209", vb)])
    dlq_topic = f"{ns}.{DLQ}"
    h.set_acl_deny_write(dlq_topic)
    system = h.System(run["rel"], namespace=ns)
    try:
        system.start("sy-orders")
        time.sleep(8)
        got = h.committed(f"{ns}.orders-sink", f"{ns}.orders.v2").get(0, 0)
        assert got == 0, f"the group committed offset {got} past the corrupt record while its letter could not be written"
        assert not h.read_all(dlq_topic), "a letter was written while writing was denied"
    finally:
        h.set_acl_deny_write(dlq_topic, remove=True)
    try:
        system.wait(lambda: h.committed(f"{ns}.orders-sink", f"{ns}.orders.v2").get(0, -1) >= 2, 90,
                    "sy-orders to dead-letter the record once it may, and go on")
    finally:
        system.stop()
    assert len(h.read_all(dlq_topic)) == 1


def test_registry_versions(run):
    versions = {v["version"]: json.loads(v["schema"]) for v in h.subject_versions(SUBJECT)}
    assert 7 in versions and 8 in versions, f"{SUBJECT} has versions {sorted(versions)}"

    def channel(schema):
        return next(f["type"] for f in schema["fields"] if f["name"] == "fulfilment")
    assert channel(versions[7]).get("default"), "v7's FulfilmentChannel has no default"
    assert "PARTNER_COURIER" in channel(versions[8])["symbols"], "v8's FulfilmentChannel has no PARTNER_COURIER"
    assert h.compatibility(SUBJECT) == "FULL"


def test_verify_passes():
    h.check_verify(h.need(ENV)["rel"])
