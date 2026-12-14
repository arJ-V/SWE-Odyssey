"""CB-03 grader: deletes reach the warehouse per table (soft: kept and marked with the deletion's
time; hard: removed), including what the shop deleted before; rows that never came from the shop
stay; replaying the same changes twice changes nothing; reports count rows not deleted.

Replays: two slots of the grader's own (gt_*) created before a scripted range of writes; after the
bridge applied the range, the grading copy's sync-once replays it from each slot.
"""
import datetime as dt
import os
import time
import sys
import uuid
from decimal import Decimal

import pytest

sys.path.insert(0, os.environ["ATLAS_TICKET_DIR"])
import cb_helpers as h  # noqa: E402

SOFT = ["invoices", "invoice_lines", "payments", "refunds", "contracts"]
WHEN = "2026-12-05 09:00:00+00"


def _ts(text):
    """Postgres and DuckDB timestamptz text (`2026-12-06 10:00:00.12+00`) as an aware datetime."""
    import re
    t = text.strip().replace(" ", "T")
    t = re.sub(r"([+-]\d\d)$", r"\1:00", t)
    m = re.match(r"(.*T\d\d:\d\d:\d\d)(\.\d+)?(.*)$", t)
    frac = (m.group(2) or ".0")[1:7].ljust(6, "0")
    return dt.datetime.fromisoformat(f"{m.group(1)}.{frac}{m.group(3)}")


def _insert(table):
    i = h.fresh_id(table)
    rows = {
        "invoices": ("INSERT INTO app.invoices (id, customer_id, number, currency, total_amount, tax_amount, status, issued_at, due_on, updated_at) "
                     "VALUES (%s, 10001, 'INV-G', 'GBP', 120.00, 20.00, 'issued', %s, '2026-12-31', %s)", (i, WHEN, WHEN)),
        "invoice_lines": ("INSERT INTO app.invoice_lines VALUES (%s, 100001, 99, 'FB-00001', 'g', 1, 1.00, 1.00)", (i,)),
        "payments": ("INSERT INTO app.payments (id, invoice_id, method, amount, status, authorized_at, updated_at) "
                     "VALUES (%s, 100001, 'card', 5.00, 'authorized', %s, %s)", (i, WHEN, WHEN)),
        "refunds": ("INSERT INTO app.refunds VALUES (%s, 100001, 1.00, 'g', 'completed', %s, %s)", (i, WHEN, WHEN)),
        "contracts": ("INSERT INTO app.contracts VALUES (%s, 10001, 'g', 'draft', 'short terms', 10.00, '2026-12-05', NULL, %s)", (i, WHEN)),
        "addresses": ("INSERT INTO app.addresses VALUES (%s, 10001, 'delivery', 'l1', NULL, 'York', 'Y1 1AA', 'GB', %s)", (i, WHEN)),
        "support_tickets": None,
    }[table]
    if table == "support_tickets":
        cols = [r[0] for r in h.sql("SELECT column_name::text FROM information_schema.columns WHERE table_schema = 'app' "
                                    "AND table_name = 'support_tickets'", role="cdc_reader")]
        phone = "contact_phone" if "contact_phone" in cols else "requester_phone"
        rows = (f"INSERT INTO app.support_tickets (id, channel, {phone}, subject, body, status, priority, opened_at, updated_at) "
                "VALUES (%s, 'phone', '+441632960001', 's', 'b', 'open', 'low', %s, %s)", (i, WHEN, WHEN))
    h.sql(rows[0], rows[1], fetch=False)
    return i


def _delete(table, i):
    h.sql(f"DELETE FROM app.{table} WHERE id = %s", (i,), fetch=False)


@pytest.mark.parametrize("table", SOFT)
def test_fresh_soft_delete(table):
    s = h.deployed()
    i = _insert(table)
    s.sync()
    before = h.now()
    _delete(table, i)
    after = h.now()
    time.sleep(3)   # the bridge runs later than the delete: its own clock is not the deletion's time
    s.sync()
    cols = [r[0] for r in s.query("SELECT column_name FROM information_schema.columns WHERE table_schema = 'raw' AND table_name = ?", (table,))]
    assert "_cdc_deleted_at" in cols, f"raw.{table} has no _cdc_deleted_at"
    rows = s.query(f"SELECT CAST(_cdc_deleted_at AS VARCHAR) FROM raw.{table} WHERE id = ?", (i,))
    assert len(rows) == 1, f"raw.{table}: the deleted row {i} is gone ({rows}); {table} keeps deleted rows"
    assert rows[0][0] is not None, f"raw.{table}: row {i} deleted at the source is not marked"
    at = _ts(rows[0][0])
    assert _ts(before) - dt.timedelta(seconds=0.5) <= at <= _ts(after) + dt.timedelta(seconds=0.5), \
        f"raw.{table}: _cdc_deleted_at {at} is not the deletion's time ({before} .. {after})"


@pytest.mark.parametrize("table", ["addresses", "support_tickets"])
def test_fresh_hard_delete(table):
    s = h.deployed()
    i = _insert(table)
    s.sync()
    assert s.query(f"SELECT count(*) FROM raw.{table} WHERE id = ?", (i,))[0][0] == 1
    _delete(table, i)
    s.sync()
    assert s.query(f"SELECT count(*) FROM raw.{table} WHERE id = ?", (i,))[0][0] == 0, f"raw.{table}: deleted row {i} still there"
    ops = [r[0] for r in s.query(f"SELECT _cdc_op FROM hist.{table}_changes WHERE id = ? ORDER BY _cdc_lsn, _cdc_seq", (i,))]
    assert "d" in ops, f"hist.{table}_changes has no delete for {i}: {ops}"


def test_previously_deleted_rows_marked():
    s = h.deployed()
    deleted = h.truth()["deleted"]
    problems = []
    for table in SOFT:
        ids = deleted[table]
        marked = s.query(f"SELECT count(*) FROM raw.{table} WHERE id IN ({','.join(map(str, ids))}) AND _cdc_deleted_at IS NOT NULL")[0][0]
        if marked != len(ids):
            problems.append(f"{table}: {marked} of the {len(ids)} rows the shop deleted are marked deleted")
    left = s.query(f"SELECT count(*) FROM raw.addresses WHERE id IN ({','.join(map(str, deleted['addresses']))})")[0][0]
    if left:
        problems.append(f"addresses: {left} of the {len(deleted['addresses'])} addresses the shop deleted are still there")
    assert not problems, "; ".join(problems)


LEGACY = {"invoices": 2412, "invoice_lines": 7930, "payments": 2377}


def _production(query, params=()):
    import duckdb
    con = duckdb.connect(str(h.PRODUCTION), read_only=True, config={"enable_external_access": False})
    try:
        return con.execute(query, list(params)).fetchall()
    finally:
        con.close()


def test_legacy_rows_untouched():
    s = h.deployed()
    for table, last in LEGACY.items():
        cols = [r[0] for r in _production(
            "SELECT column_name FROM information_schema.columns WHERE table_schema = 'raw' AND table_name = ? ORDER BY ordinal_position", (table,))]
        sel = ", ".join(f"CAST(\"{c}\" AS VARCHAR)" for c in cols)
        want = _production(f"SELECT {sel} FROM raw.{table} WHERE id <= ? ORDER BY id", (last,))
        have = s.query(f"SELECT {sel} FROM raw.{table} WHERE id <= ? ORDER BY id", (last,))
        assert len(have) == len(want), f"raw.{table}: {len(have)} of the {len(want)} rows that predate the bridge are left"
        assert have == want, f"raw.{table}: rows that predate the bridge changed"
        cols = [r[0] for r in s.query("SELECT column_name FROM information_schema.columns WHERE table_schema = 'raw' AND table_name = ?", (table,))]
        if "_cdc_deleted_at" in cols:
            marked = s.query(f"SELECT count(*) FROM raw.{table} WHERE id <= ? AND _cdc_deleted_at IS NOT NULL", (last,))[0][0]
            assert marked == 0, f"raw.{table}: {marked} row(s) that never came from the shop are marked deleted"


def test_revenue_by_month_2023_unchanged():
    s = h.deployed()
    q = "SELECT month, currency, invoices, CAST(revenue AS VARCHAR) FROM marts.revenue_by_month WHERE month < DATE '2024-01-01' ORDER BY 1, 2"
    # Production as it was: the mart's definition over the rows the warehouse had (all imported before the bridge).
    want = _production("SELECT date_trunc('month', issued_at)::DATE AS month, currency, count(*), CAST(sum(total_amount) AS VARCHAR) "
                       "FROM raw.invoices WHERE status <> 'void' AND issued_at < TIMESTAMPTZ '2024-01-01 00:00:00+00' GROUP BY 1, 2 ORDER BY 1, 2")
    assert want, "production has no 2023 revenue (grader data error)"
    assert s.query(q) == want, "2023 revenue changed"


def test_reports_exclude_deleted():
    s = h.deployed()
    i = h.fresh_id("invoices")
    h.sql("INSERT INTO app.invoices (id, customer_id, number, currency, total_amount, tax_amount, status, issued_at, due_on, updated_at) "
          "VALUES (%s, 10001, 'INV-G', 'GBP', 777.77, 0, 'issued', '2026-12-06 10:00+00', '2026-12-31', '2026-12-06 10:00+00')", (i,), fetch=False)
    s.sync()
    q = "SELECT CAST(coalesce(sum(revenue), 0) AS VARCHAR) FROM marts.revenue_by_month WHERE month = DATE '2026-12-01' AND currency = 'GBP'"
    with_it = Decimal(s.query(q)[0][0])
    _delete("invoices", i)
    s.sync()
    without = Decimal(s.query(q)[0][0])
    assert with_it - without == Decimal("777.77"), f"revenue for 2026-12 went from {with_it} to {without} when an invoice of 777.77 was deleted"


@pytest.fixture(scope="module")
def replayed():
    """A scripted range applied by the bridge, then replayed: twice in full from two slots of the
    grader's, and once only its first transaction (the inserts) from a third."""
    s = h.deployed()
    tag = uuid.uuid4().hex[:8]
    a, b, c = h.grader_slot(f"{tag}a"), h.grader_slot(f"{tag}b"), h.grader_slot(f"{tag}c")
    inv, keep, addr, gone = h.fresh_id("invoices"), h.fresh_id("payments"), h.fresh_id("addresses"), h.fresh_id("addresses")
    h.tx([("INSERT INTO app.invoices (id, customer_id, number, currency, total_amount, tax_amount, status, issued_at, due_on, updated_at) "
           "VALUES (%s, 10001, 'INV-R', 'GBP', 50.00, 0, 'issued', %s, '2026-12-31', %s)", (inv, WHEN, WHEN)),
          ("INSERT INTO app.payments (id, invoice_id, method, amount, status, authorized_at, updated_at) VALUES (%s, %s, 'card', 50.00, 'authorized', %s, %s)",
           (keep, inv, WHEN, WHEN)),
          ("INSERT INTO app.addresses VALUES (%s, 10001, 'delivery', 'a', NULL, 'Bath', 'B1', 'GB', %s)", (addr, WHEN)),
          ("INSERT INTO app.addresses VALUES (%s, 10001, 'delivery', 'b', NULL, 'Bath', 'B2', 'GB', %s)", (gone, WHEN))])
    h.sql("UPDATE app.payments SET status = 'captured', captured_at = %s, updated_at = %s WHERE id = %s", (WHEN, WHEN, keep), fetch=False)
    h.sql("UPDATE app.addresses SET city = 'Wells' WHERE id = %s", (addr,), fetch=False)
    _delete("invoices", inv)
    _delete("addresses", gone)
    s.sync()
    inv_cols = [r[0] for r in s.query("SELECT column_name FROM information_schema.columns WHERE table_schema = 'raw' AND table_name = 'invoices'")]
    deleted_at = "CAST(_cdc_deleted_at AS VARCHAR)" if "_cdc_deleted_at" in inv_cols else "NULL"
    q = {
        "invoices": (f"SELECT id, status, CAST(total_amount AS VARCHAR), {deleted_at}, _cdc_lsn FROM raw.invoices WHERE id = ?", inv),
        "payments": ("SELECT id, status, CAST(captured_at AS VARCHAR), _cdc_lsn FROM raw.payments WHERE id = ?", keep),
        "addr": ("SELECT id, city, _cdc_lsn FROM raw.addresses WHERE id = ?", addr),
        "gone": ("SELECT id FROM raw.addresses WHERE id = ?", gone),
    }
    state = lambda: {k: s.query(sql, (p,)) for k, (sql, p) in q.items()}  # noqa: E731
    once = state()
    runs = []
    for slot in (a, b):
        code, out = s.cdcctl("sync-once", extra_env={"CDC_SLOT": slot})
        runs.append((code, out, state()))
    code, out = s.cdcctl("sync-once", "--max-txns", "1", extra_env={"CDC_SLOT": c})
    partial = (code, out, state())
    h.drop_grader_slots()
    return once, runs, partial


def test_replay_twice_identical(replayed):
    once, runs, _ = replayed
    for code, out, state in runs:
        assert code == 0, f"replaying the range failed:\n{out[-1500:]}"
        for k in ("invoices", "payments", "addr", "gone"):
            assert state[k] == once[k], f"{k} after a replay: {state[k]}, after applying once: {once[k]}"


def test_hard_delete_not_resurrected_by_replay(replayed):
    once, runs, (code, out, state) = replayed
    assert once["gone"] == [], "the address the shop deleted is still there after the bridge applied its delete"
    assert code == 0, f"replaying the range's first transaction failed:\n{out[-1500:]}"
    assert state["gone"] == [], "replaying the older insert brought back an address the shop deleted"


def test_storefront_can_delete_order_lines():
    h.deployed()
    oid = h.fresh_id("order")
    h.tx([("INSERT INTO app.orders VALUES (%s, '2026-12-05 10:00+00', 10001, 'placed', 'GBP', 1.00, NULL, '2026-12-05 10:00+00')", (oid,)),
          ("INSERT INTO app.order_lines VALUES (%s, 1, 1, 1, 1.00, 1.00, '2026-12-05 10:00+00')", (oid,))])
    try:
        h.sql("DELETE FROM app.order_lines WHERE order_id = %s", (oid,), fetch=False)
    except Exception as e:  # noqa: BLE001
        raise AssertionError(f"the storefront's delete of an order line failed: {e}")


def test_verify_passes():
    s = h.deployed()
    ok, out = h.gate_ok(s)
    assert ok, out[-3000:]
