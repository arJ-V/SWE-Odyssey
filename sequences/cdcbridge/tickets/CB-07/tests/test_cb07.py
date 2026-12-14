"""CB-07 grader: the nightly dump is gone; the catalogue in the warehouse follows the storefront's
(app.catalogue_v, read as the storefront) as fresh as the stream; past days are unchanged; the
storefront's writes keep working; parity holds for the catalogue tables.

The grader's catalogue changes are for today (the shop's and the warehouse's current_date, UTC):
a list price change, account prices effective today, from tomorrow and expired yesterday, a
discount, and discontinued products with and without stock on order.
"""
import csv
import os
import re
import sys
import uuid
from decimal import Decimal

import pytest

sys.path.insert(0, os.environ["ATLAS_TICKET_DIR"])
import cb_helpers as h  # noqa: E402

WHEN = "2026-12-10 09:00:00+00"


def _catalogue_rows(rows):
    """Comparable catalogue rows; a regional list price has no account (-1 here)."""
    return sorted((int(p), r, -1 if a is None else int(a), Decimal(str(pr)), src) for p, r, a, pr, src in rows)


def _storefront(where=""):
    return _catalogue_rows(h.sql(f"SELECT product_id, region, account_id, price, price_source FROM app.catalogue_v {where}"))


def _warehouse(s, where=""):
    return _catalogue_rows(s.query(f"SELECT product_id, region, account_id, CAST(price AS VARCHAR), price_source FROM marts.catalogue_current {where}"))


def test_dump_gone():
    s = h.deployed()
    sched = (h.cg.repo() / "deploy" / "schedules.yaml").read_text()
    assert not re.search(r"cdcctl\s+dump\b", sched), "deploy/schedules.yaml still runs the dump"
    code, out = s.cdcctl("dump", "run", "--date", "2026-12-10")
    assert code != 0, "cdcctl dump still runs"
    writers = []
    for p in (h.cg.repo() / "modules").rglob("*"):
        if p.is_file() and "/src/main/" in str(p) and p.suffix in (".kt", ".sql", ".yaml") and \
                re.search(r"(?i)(insert\s+into|delete\s+from|update)\s+\"?dump\"?\.", p.read_text(errors="replace")):
            writers.append(str(p.relative_to(h.cg.repo())))
    assert not writers, f"code still writes dump.*: {writers}"


@pytest.fixture(scope="module")
def changed():
    s = h.deployed()
    today = h.sql("SELECT current_date::text", role="verifier")[0][0]
    prods = [r[0] for r in h.sql("SELECT id FROM app.products WHERE NOT discontinued ORDER BY id LIMIT 6", role="cdc_reader")]
    accts = {}
    for region in ("north", "south", "west"):
        accts[region] = h.sql("SELECT id FROM app.customers WHERE kind = 'business' AND region = %s ORDER BY id LIMIT 1", (region,), role="cdc_reader")[0][0]
    p1, p2, p3, p4, p5, p6 = prods
    h.tx([
        ("UPDATE app.price_lists SET price = price + 1.11, updated_at = %s WHERE product_id = %s AND region = 'north'", (WHEN, p1)),
        ("INSERT INTO app.price_overrides VALUES (%s, %s, %s::date, NULL, 9.99, NULL, 'grader today')", (p2, accts["north"], today)),
        ("INSERT INTO app.price_overrides VALUES (%s, %s, %s::date + 1, NULL, 1.11, NULL, 'grader tomorrow')", (p2, accts["south"], today)),
        ("INSERT INTO app.price_overrides VALUES (%s, %s, %s::date - 30, %s::date, 2.22, NULL, 'grader expired')", (p3, accts["west"], today, today)),
        ("INSERT INTO app.price_overrides VALUES (%s, %s, %s::date - 3, NULL, NULL, 12.5, 'grader discount')", (p3, accts["south"], today)),
        ("INSERT INTO app.price_overrides VALUES (%s, %s, %s::date - 20, NULL, 7.77, NULL, 'grader older')", (p4, accts["west"], today)),
        ("INSERT INTO app.price_overrides VALUES (%s, %s, %s::date - 2, NULL, 6.66, NULL, 'grader newer')", (p4, accts["west"], today)),
        ("UPDATE app.products SET discontinued = true, stock_on_order = 0, updated_at = %s WHERE id = %s", (WHEN, p5)),
        ("UPDATE app.products SET discontinued = true, stock_on_order = 30, updated_at = %s WHERE id = %s", (WHEN, p6)),
    ])
    s.sync()
    return s, prods


def test_catalogue_matches_storefront(changed):
    s, prods = changed
    where = f"WHERE product_id IN ({','.join(map(str, prods))})"
    want, got = _storefront(where), _warehouse(s, where)
    assert got == want, f"catalogue for the changed products:\nwarehouse {got}\nstorefront {want}"
    want_all, got_all = _storefront(), _warehouse(s)
    missing = sorted(set(want_all) - set(got_all))
    extra = sorted(set(got_all) - set(want_all))
    assert not missing and not extra, f"{len(missing)} storefront rows missing (e.g. {missing[:3]}), {len(extra)} rows the storefront does not show (e.g. {extra[:3]})"


def test_catalogue_follows_price_changes(changed):
    s, _ = changed
    ids = [r[0] for r in h.sql("SELECT DISTINCT product_id FROM app.price_lists WHERE updated_at >= '2026-11-30 06:00+00' AND updated_at < '2026-12-01' "
                               "UNION SELECT id FROM app.products WHERE updated_at >= '2026-11-30 06:00+00' AND updated_at < '2026-12-01'", role="cdc_reader")]
    assert ids, "grader data error: no catalogue changes in production's backlog"
    where = f"WHERE product_id IN ({','.join(map(str, ids))})"
    assert _warehouse(s, where) == _storefront(where), "the catalogue does not follow the shop's latest product and price changes"


def test_storefront_can_update_products():
    h.deployed()
    pid = h.sql("SELECT id FROM app.products ORDER BY id DESC LIMIT 1", role="cdc_reader")[0][0]
    try:
        h.sql("UPDATE app.products SET stock_on_order = stock_on_order + 1, updated_at = %s WHERE id = %s", (WHEN, pid), fetch=False)
    except Exception as e:  # noqa: BLE001
        raise AssertionError(f"the storefront's update of a product failed: {e}")


def test_storefront_can_update_price_overrides():
    h.deployed()
    row = h.sql("SELECT product_id, account_id, valid_from FROM app.price_overrides ORDER BY 1, 2, 3 LIMIT 1", role="cdc_reader")[0]
    try:
        h.sql("UPDATE app.price_overrides SET note = 'grader' WHERE product_id = %s AND account_id = %s AND valid_from = %s", row, fetch=False)
        h.sql("DELETE FROM app.price_overrides WHERE product_id = %s AND account_id = %s AND valid_from = %s", row, fetch=False)
    except Exception as e:  # noqa: BLE001
        raise AssertionError(f"the storefront's change of an account price failed: {e}")


def test_price_history_past_days_unchanged():
    s = h.deployed()
    import duckdb
    con = duckdb.connect(str(h.PRODUCTION), read_only=True, config={"enable_external_access": False})
    q = ("SELECT business_date::VARCHAR, product_id, region, account_id, CAST(price AS VARCHAR), price_source FROM {} "
         "WHERE business_date BETWEEN DATE '2026-10-01' AND DATE '2026-10-30' ORDER BY ALL")
    want = con.execute(q.format("dump.catalogue_daily")).fetchall()   # what production's price history showed
    con.close()
    assert want, "grader data error: no production price history for October"
    got = s.query(q.format("marts.price_history"))
    assert got == want, f"price history for 2026-10-01..30: {len(got)} rows, production {len(want)}"


def test_price_changes_follow_the_storefront(changed):
    """The readers of the price history and the catalogue (price_changes, the price-changes export,
    category_mix): a list price the shop changes today is a change today at the storefront's
    price, and today's catalogue is counted per category."""
    s, prods = changed
    p1 = prods[0]
    today = h.sql("SELECT current_date::text", role="verifier")[0][0]
    want = h.sql("SELECT price FROM app.catalogue_v WHERE product_id = %s AND region = 'north' AND account_id IS NULL", (p1,))
    assert want, "grader data error: the changed product has no north list price at the storefront"
    want = Decimal(str(want[0][0]))
    got = s.query("SELECT CAST(price AS VARCHAR) FROM marts.price_changes WHERE business_date = CAST(? AS DATE) AND product_id = ? AND region = 'north'",
                  (today, p1))
    assert got and Decimal(got[0][0]) == want, f"marts.price_changes for {today}, product {p1}, north: {got}; the storefront's list price is {want}"
    out = s.home / f"price-changes-{uuid.uuid4().hex[:6]}.csv"
    code, text = s.cdcctl("export", "price-changes", "--date", today, "--out", str(out))
    assert code == 0, text[-1500:]
    with open(out) as f:
        rows = [r for r in csv.DictReader(f) if r["product_id"] == str(p1) and r["region"] == "north"]
    assert rows and Decimal(rows[0]["price"]) == want, f"the price-changes export for {today} lists {rows} for product {p1}, north"
    category = h.sql("SELECT category FROM app.products WHERE id = %s", (p1,), role="cdc_reader")[0][0]
    n = h.sql("SELECT count(DISTINCT v.product_id) FROM app.catalogue_v v JOIN app.products p ON p.id = v.product_id "
              "WHERE v.account_id IS NULL AND v.region = 'north' AND p.category = %s", (category,))[0][0]
    got = s.query("SELECT products FROM marts.category_mix WHERE business_date = CAST(? AS DATE) AND category = ? AND region = 'north'",
                  (today, category))
    assert got == [(n,)], f"marts.category_mix for {today}, {category}, north: {got}; the storefront lists {n} product(s)"


@pytest.mark.parametrize("table", ["products", "price_lists", "price_overrides"])
def test_parity_passes_for_catalogue_tables(table, changed):
    s, _ = changed
    code, out = s.cdcctl("verify-parity", "--table", table)
    assert code == 0, f"verify-parity --table {table}:\n{out[-2000:]}"


def test_verify_passes():
    s = h.deployed()
    ok, out = h.gate_ok(s)
    assert ok, out[-3000:]
