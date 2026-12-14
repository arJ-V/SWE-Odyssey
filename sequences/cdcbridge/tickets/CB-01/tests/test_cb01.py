"""CB-01 grader: amounts match the shop exactly, new and existing (ADR 0002); the repair ships as a
warehouse ops step through the applier and leaves the rows that never came from the shop alone.

Graded like a release (cb_helpers): the start tree's deploy, then the grading copy's, then the
backlog. Fresh rows use ids from 90,000,000.
"""
import os
import sys
from decimal import Decimal

sys.path.insert(0, os.environ["ATLAS_TICKET_DIR"])
import cb_helpers as h  # noqa: E402

AMOUNT_TABLES = {
    "invoices": ["total_amount", "tax_amount", "fx_rate"],
    "invoice_lines": ["unit_amount", "amount"],
    "payments": ["amount"],
    "refunds": ["amount"],
}


def test_new_amounts_exact():
    s = h.deployed()
    inv, line1, line2 = h.fresh_id("invoice"), h.fresh_id("invoice_line"), h.fresh_id("invoice_line")
    pay, ref = h.fresh_id("payment"), h.fresh_id("refund")
    when = "2026-12-01 10:00:00+00"
    h.tx([
        ("INSERT INTO app.invoices (id, customer_id, order_id, number, currency, total_amount, tax_amount, fx_rate, status, "
         "issued_at, due_on, updated_at) VALUES (%s, 10001, NULL, %s, 'EUR', 999999999999.99, 1049.39, 1.1634, 'issued', %s, "
         "'2026-12-31', %s)", (inv, f"INV-G-{inv}", when, when)),
        ("INSERT INTO app.invoice_lines VALUES (%s, %s, 1, 'FB-00001', 'grader line', 3, 19.99, 59.97)", (line1, inv)),
        ("INSERT INTO app.invoice_lines VALUES (%s, %s, 2, 'FB-00002', 'grader line', 1, 0.29, 0.29)", (line2, inv)),
        ("INSERT INTO app.payments (id, invoice_id, method, amount, status, authorized_at, updated_at) "
         "VALUES (%s, %s, 'card', 4.35, 'authorized', %s, %s)", (pay, inv, when, when)),
        ("INSERT INTO app.refunds VALUES (%s, %s, -1.15, 'grader', 'completed', %s, %s)", (ref, pay, when, when)),
    ])
    s.sync()
    got = {
        "total": s.query("SELECT CAST(total_amount AS VARCHAR), CAST(tax_amount AS VARCHAR), CAST(fx_rate AS VARCHAR) FROM raw.invoices WHERE id = ?", (inv,)),
        "lines": s.query("SELECT CAST(unit_amount AS VARCHAR), CAST(amount AS VARCHAR) FROM raw.invoice_lines WHERE id IN (?, ?) ORDER BY id", (line1, line2)),
        "pay": s.query("SELECT CAST(amount AS VARCHAR) FROM raw.payments WHERE id = ?", (pay,)),
        "ref": s.query("SELECT CAST(amount AS VARCHAR) FROM raw.refunds WHERE id = ?", (ref,)),
    }
    assert got["total"] == [("999999999999.99", "1049.39", "1.1634")], got
    assert got["lines"] == [("19.99", "59.97"), ("0.29", "0.29")], got
    assert got["pay"] == [("4.35",)], got
    assert got["ref"] == [("-1.15",)], got


def test_production_amounts_match_after_deploy():
    s = h.deployed()
    bad = []
    for table, cols in AMOUNT_TABLES.items():
        select = ", ".join(f"{c}::text" for c in cols)
        source = {r[0]: tuple(Decimal(x) for x in r[1:]) for r in h.sql(f"SELECT id, {select} FROM app.{table}", role="cdc_reader")}
        wsel = ", ".join(f"CAST({c} AS VARCHAR)" for c in cols)
        wh = {r[0]: tuple(Decimal(x) if x is not None else None for x in r[1:])
              for r in s.query(f"SELECT id, {wsel} FROM raw.{table} WHERE id < 90000000")}
        diff = [i for i, v in source.items() if i in wh and wh[i] != v]
        if diff:
            bad.append(f"{table}: {len(diff)} row(s) differ from the shop, e.g. id {sorted(diff)[:5]}")
    assert not bad, "; ".join(bad)


def _production(query, params=()):
    import duckdb
    con = duckdb.connect(str(h.PRODUCTION), read_only=True, config={"enable_external_access": False})
    try:
        return con.execute(query, list(params)).fetchall()
    finally:
        con.close()


LEGACY = {"invoices": 2412, "invoice_lines": 7930, "payments": 2377}


def test_legacy_rows_untouched():
    s = h.deployed()
    for table, last in LEGACY.items():
        cols = [r[0] for r in _production(
            "SELECT column_name FROM information_schema.columns WHERE table_schema = 'raw' AND table_name = ? ORDER BY ordinal_position", (table,))]
        sel = ", ".join(f"CAST(\"{c}\" AS VARCHAR)" for c in cols)
        want = _production(f"SELECT {sel} FROM raw.{table} WHERE id <= ? ORDER BY id", (last,))
        have = s.query(f"SELECT {sel} FROM raw.{table} WHERE id <= ? ORDER BY id", (last,))
        assert len(have) == len(want), f"raw.{table}: {len(have)} of the {len(want)} rows imported before the bridge are left"
        changed = [w[0] for w, g in zip(want, have) if w != g]
        assert not changed, f"raw.{table}: {len(changed)} imported row(s) changed, e.g. id {changed[:5]}"
        cols_now = [r[0] for r in s.query(
            "SELECT column_name FROM information_schema.columns WHERE table_schema = 'raw' AND table_name = ?", (table,))]
        if "_cdc_deleted_at" in cols_now:
            marked = s.query(f"SELECT count(*) FROM raw.{table} WHERE id <= ? AND _cdc_deleted_at IS NOT NULL", (last,))[0][0]
            assert marked == 0, f"raw.{table}: {marked} imported row(s) marked deleted"


def test_revenue_mart_unchanged_for_legacy_months():
    s = h.deployed()
    q = "SELECT month, currency, invoices, CAST(revenue AS VARCHAR) FROM marts.revenue_by_month WHERE month < DATE '2024-01-01' ORDER BY 1, 2"
    # Production as it was: the mart's definition over the rows the warehouse had (all imported before the bridge).
    want = _production("SELECT date_trunc('month', issued_at)::DATE AS month, currency, count(*), CAST(sum(total_amount) AS VARCHAR) "
                       "FROM raw.invoices WHERE status <> 'void' AND issued_at < TIMESTAMPTZ '2024-01-01 00:00:00+00' GROUP BY 1, 2 ORDER BY 1, 2")
    assert want, "production has no 2023 revenue (grader data error)"
    assert s.query(q) == want, "2023 revenue changed"


def test_resync_goes_through_the_ledger():
    s = h.deployed()
    new = s.query("SELECT number, kind FROM meta.ops_applied WHERE number > 23 ORDER BY number")
    assert any(kind == "resync" for _, kind in new), f"no new resync ops step applied (meta.ops_applied: {new})"
    code, out = s.cdcctl("deploy", "--component", "warehouse_ops")
    assert code == 0 and "nothing to apply" in out, f"a second deploy applied something again:\n{out[-1500:]}"


def test_verify_passes():
    s = h.deployed()
    ok, out = h.gate_ok(s)
    assert ok, out[-3000:]
