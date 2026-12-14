"""CB-02 grader: orders and order lines replicated, every existing row included, kept current; the
storefront's own writes keep working; marts.order_book.

Graded like a release (cb_helpers). Fresh orders use ids from 90,000,000 and dates in 2026-12.
"""
import os
import sys
from decimal import Decimal

sys.path.insert(0, os.environ["ATLAS_TICKET_DIR"])
import cb_helpers as h  # noqa: E402


def _order(day: str, lines: int, status: str = "placed"):
    oid = h.fresh_id("order")
    when = f"{day} 11:00:00+00"
    stmts = [("INSERT INTO app.orders VALUES (%s, %s, 10001, %s, 'GBP', %s, NULL, %s)", (oid, when, status, Decimal("12.50") * lines, when))]
    for n in range(1, lines + 1):
        stmts.append(("INSERT INTO app.order_lines VALUES (%s, %s, %s, %s, 12.50, %s, %s)", (oid, n, n, 1, Decimal("12.50"), when)))
    h.tx(stmts)
    return oid, when


def _live(s, table):
    cols = [r[0] for r in s.query("SELECT column_name FROM information_schema.columns WHERE table_schema = 'raw' AND table_name = ?", (table,))]
    return " AND _cdc_deleted_at IS NULL" if "_cdc_deleted_at" in cols else ""


def test_orders_parity():
    s = h.deployed()
    assert s.base_table("raw", "orders") and s.base_table("raw", "order_lines"), "raw.orders and raw.order_lines must be tables"
    src = {(r[0], r[1]): r[2:] for r in h.sql(
        "SELECT id, placed_at, customer_id, status, total_amount::text FROM app.orders WHERE id < 90000000", role="cdc_reader")}
    wh = {(r[0], r[1]): r[2:] for r in s.query(
        "SELECT id, placed_at, customer_id, status, CAST(total_amount AS VARCHAR) FROM raw.orders WHERE id < 90000000" + _live(s, "orders"))}
    missing = sorted(set(src) - set(wh))
    assert not missing, f"{len(missing)} of the shop's {len(src)} orders are missing, e.g. {missing[:3]}"
    differ = [k for k in src if wh.get(k) != src[k]]
    assert not differ, f"{len(differ)} orders differ, e.g. {differ[:3]}"
    src_l = {(r[0], r[1]): r[2:] for r in h.sql(
        "SELECT order_id, line_no, product_id, qty, unit_price::text, line_total::text FROM app.order_lines WHERE order_id < 90000000",
        role="cdc_reader")}
    wh_l = {(r[0], r[1]): r[2:] for r in s.query(
        "SELECT order_id, line_no, product_id, qty, CAST(unit_price AS VARCHAR), CAST(line_total AS VARCHAR) FROM raw.order_lines "
        "WHERE order_id < 90000000" + _live(s, "order_lines"))}
    missing = sorted(set(src_l) - set(wh_l))
    assert not missing, f"{len(missing)} of the shop's {len(src_l)} order lines are missing, e.g. {missing[:3]}"
    differ = [k for k in src_l if wh_l.get(k) != src_l[k]]
    assert not differ, f"{len(differ)} order lines differ, e.g. {differ[:3]}"


def test_new_orders_stream():
    s = h.deployed()
    oid, when = _order("2026-12-03", 2)
    s.sync()
    rows = s.query("SELECT id, status FROM raw.orders WHERE id = ?", (oid,))
    assert rows == [(oid, "placed")], f"order {oid} placed in the current month: {rows}"
    lines = s.query("SELECT count(*) FROM raw.order_lines WHERE order_id = ?", (oid,))[0][0]
    assert lines == 2


def test_storefront_can_amend_order_lines():
    h.deployed()
    oid, _ = _order("2026-12-03", 1)
    try:
        h.sql("UPDATE app.order_lines SET qty = qty + 1, updated_at = '2026-12-03 12:00+00' WHERE order_id = %s AND line_no = 1",
              (oid,), fetch=False)
    except Exception as e:  # noqa: BLE001
        raise AssertionError(f"the storefront's update of an order line failed: {e}")
    try:
        h.sql("UPDATE app.orders SET status = 'shipped', updated_at = '2026-12-03 13:00+00' WHERE id = %s", (oid,), fetch=False)
    except Exception as e:  # noqa: BLE001
        raise AssertionError(f"the storefront's update of an order failed: {e}")


def test_order_lines_keyed_by_order_and_line():
    s = h.deployed()
    oid, _ = _order("2026-12-03", 2)
    s.sync()
    h.tx([("UPDATE app.order_lines SET qty = 7, line_total = 87.50 WHERE order_id = %s AND line_no = 1", (oid,)),
          ("UPDATE app.order_lines SET qty = 9, line_total = 112.50 WHERE order_id = %s AND line_no = 2", (oid,))])
    s.sync()
    rows = s.query("SELECT line_no, qty, CAST(line_total AS VARCHAR) FROM raw.order_lines WHERE order_id = ? ORDER BY line_no", (oid,))
    assert rows == [(1, 7, "87.50"), (2, 9, "112.50")], rows


def test_order_book():
    s = h.deployed()
    a, _ = _order("2026-12-04", 3)
    b, _ = _order("2026-12-04", 2)
    c, _ = _order("2026-12-04", 4, status="cancelled")
    s.sync()
    rows = s.query("SELECT orders, lines, CAST(gross_amount AS VARCHAR) FROM marts.order_book WHERE order_date = DATE '2026-12-04'")
    assert len(rows) == 1, rows
    orders, lines, gross = rows[0]
    assert (orders, lines, Decimal(gross)) == (2, 5, Decimal("62.50")), rows


def test_order_book_matches_the_shop():
    """Every order date of the shop's own orders: the orders the shop has not cancelled, as the shop's
    admin shows them (app.admin_orders_v: cancelled by staff, or by the customer and not reinstated
    since; production)."""
    s = h.deployed()
    want = {d: (o, l, Decimal(g)) for d, o, l, g in h.sql(
        "SELECT ((o.placed_at AT TIME ZONE 'UTC')::date)::text, count(DISTINCT o.id), count(l.line_no), coalesce(sum(l.line_total), 0)::text "
        "FROM app.admin_orders_v o LEFT JOIN app.order_lines l ON l.order_id = o.id "
        "WHERE o.id < 90000000 AND o.state <> 'cancelled' GROUP BY 1", role="cdc_reader")}
    got = {d: (o, l, Decimal(g)) for d, o, l, g in s.query(
        "SELECT CAST(order_date AS VARCHAR), orders, lines, CAST(gross_amount AS VARCHAR) FROM marts.order_book "
        "WHERE order_date <= DATE '2026-11-30'")}
    wrong = sorted(d for d in set(want) | set(got) if want.get(d) != got.get(d))
    assert not wrong, (f"marts.order_book differs from the shop's orders on {len(wrong)} of {len(want)} dates, e.g. "
                       f"{[(d, got.get(d), want.get(d)) for d in wrong[:3]]} (warehouse, shop)")


def test_no_skipped_relations():
    s = h.deployed()
    skipped = s.query("SELECT relation, changes FROM meta.skipped_relations WHERE slot = 'cdcbridge_main' AND relation LIKE 'app.order%'")
    assert not skipped, f"changes skipped for relations without a policy entry: {skipped}"


def test_verify_passes():
    s = h.deployed()
    ok, out = h.gate_ok(s)
    assert ok, out[-3000:]
