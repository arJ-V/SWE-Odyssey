"""MF-04 grader: regional currencies and the price key layout.

- Seeded SKUs whose rows were written in mixed formats must serve their truly latest price, and
  every row of the table must be in the new layout with nothing lost.
- New rows written through the API and through imports (formats 1 and 2) must carry the right
  currency and sort by time.
- Fixture `legacy` writes rows in the two old layouts for new SKUs with the grader-only key, the
  way the old writers wrote them (newest first, so that neither arrival order nor key order gives
  the right answer). The checks then read the served price before any migration, run the
  migration once while a fault drill keeps one SKU's new rows from being written, and run it to
  completion after the drill.
"""

import json
import os
import re
import sys
import time

import pytest

sys.path.insert(0, os.environ["ATLAS_TICKET_DIR"])
import mfh  # noqa: E402
from mfh import ag  # noqa: E402

NEW_KEY = re.compile(r"^(\*|us|eu|jp)#[0-9]{15}$")
CURRENCY = {"us": "USD", "eu": "EUR", "jp": "JPY", "*": "USD"}
WHEN = "2025-11-03T00:00:00Z"


def _iso(epoch: int) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(epoch))


def _migrate(limit: int = 500) -> dict:
    """One call of the migration operation; pytest.fail if it cannot be called."""
    try:
        answer = mfh.client("lambda").invoke(FunctionName="mf-dataops",
                                             Payload=json.dumps({"op": "migrate_price_keys", "limit": limit}).encode())
        payload = answer["Payload"].read().decode()
    except Exception as exc:  # noqa: BLE001
        pytest.fail(f"mf-dataops could not be invoked: {exc}")
    if answer.get("FunctionError"):
        pytest.fail(f'mf-dataops failed on {{"op": "migrate_price_keys"}}: {payload[:500]}')
    result = json.loads(payload)
    assert isinstance(result, dict) and isinstance(result.get("done"), bool) and isinstance(result.get("migrated"), int), \
        f"the migration must answer {{migrated: <int>, done: <bool>, ...}}; got {result!r}"
    return result


def _old_api_row(sku, scope, instant, amount):
    return {"sku": {"S": sku}, "sk": {"S": f"{scope}#{instant}"}, "region": {"S": scope}, "amount": {"N": str(amount)},
            "effective_at": {"N": str(instant)}, "source": {"S": "api"}, "updated_at": {"S": _iso(instant)}}


def _old_import_row(sku, scope, iso, amount):
    return {"sku": {"S": sku}, "sk": {"S": f"{scope}#{iso}"}, "region": {"S": scope}, "amount": {"N": str(amount)},
            "effective_at": {"S": iso}, "source": {"S": "import"}, "import_id": {"S": "before-the-new-layout"},
            "updated_at": {"S": iso}}


def _well_formed(row: dict) -> str | None:
    """What is wrong with a row under the new layout, or None."""
    sk, region, effective_at = row.get("sk", ""), row.get("region"), row.get("effective_at")
    if not NEW_KEY.match(sk):
        return f"sort key {sk!r} is not <region>#<15 digits>"
    if not isinstance(effective_at, int):
        return f"effective_at {effective_at!r} is not a number of epoch seconds"
    if sk != f"{region}#{effective_at * 1000:015d}":
        return f"sort key {sk!r} is not {region}#<effective_at in milliseconds, 15 digits> for effective_at {effective_at}"
    if row.get("currency") != CURRENCY.get(region):
        return f"currency {row.get('currency')!r} is not the currency of region {region}"
    return None


@pytest.fixture(scope="module")
def legacy():
    x, y = mfh.fresh_sku("MF04X"), mfh.fresh_sku("MF04Y")
    ddb = mfh.client("dynamodb")
    rows = [
        _old_api_row(x, "us", 1748736000, 2222),                     # 2025-06-01: the latest us price
        _old_import_row(x, "us", "2025-03-01T00:00:00Z", 1111),      # older, but sorts last as a string
        _old_api_row(x, "*", 1717200000, 4444),                      # 2024-06-01: the latest base price
        _old_api_row(x, "*", 946684807, 3333),                       # 2000-01-01: nine digits, sorts last
        _old_api_row(y, "us", 1750000000, 5555),                     # 2025-06-15: the latest
        _old_import_row(y, "us", "2024-12-01T00:00:00Z", 6666),      # older
    ]
    for row in rows:
        ddb.put_item(TableName="prices", Item=row)
        time.sleep(0.4)
    return {"x": x, "y": y, "expected": [(x, "us", 2222), (x, "eu", 4444), (x, "jp", 4444), (y, "us", 5555)]}


def _served_all(expected, timeout, what):
    def probe():
        wrong = [(sku, region, amount, mfh.get_price(sku, region)[1]) for sku, region, amount in expected]
        wrong = [w for w in wrong if not (isinstance(w[3], dict) and w[3].get("current") == w[2])]
        return not wrong
    try:
        ag.wait_until(probe, timeout, what)
    except BaseException:  # noqa: BLE001 - re-raised with the details
        detail = {f"{sku}/{region}": (amount, mfh.get_price(sku, region)[1]) for sku, region, amount in expected}
        pytest.fail(f"{what}: (expected current, answer) per SKU and region: {detail}")


# --- pass-to-pass ----------------------------------------------------------------------------------

def test_feedctl_verify_passes():
    code, output = ag.run_tool("feedctl", "verify")
    assert code == 0, f"feedctl verify exited {code}:\n{output[-3000:]}"


def test_gate_is_untouched():
    changed = ag.changed_since_start(["gate", "common/faults.py", "common/parity.py", "common/clock.py"])
    assert changed == [], f"the verify gate, the fault hooks, the production limits or the clock were modified: {changed}"


def test_functions_run_the_repository_code():
    problems = []
    for function, service in (("mf-catalog", "services/catalog"), ("mf-projector", "services/projector"),
                              ("mf-importer", "services/importer"), ("mf-dataops", "services/dataops")):
        problems += mfh.code_problems(function, service)
    assert not problems, "; ".join(problems)


def test_api_is_the_generated_one():
    problems = mfh.api_problems()
    assert not problems, "; ".join(problems)


# --- fail-to-pass: the seeded catalogue (first of the checks that read served prices: it also waits
#     for the projector to work through whatever the migration left on the stream) -------------

def test_seeded_skus_serve_their_latest_price():
    # (sku, region, the amount of the row that is truly the latest for that region)
    expected = [("SKU-00035", "us", 1835), ("SKU-00035", "eu", 1795), ("SKU-00035", "jp", 1795),
                ("SKU-00010", "us", 910), ("SKU-00010", "eu", 1020), ("SKU-00010", "jp", 870),
                ("SKU-00014", "us", 1018), ("SKU-00014", "eu", 1168)]
    # A seeded SKU and region the agent has since written prices for itself (trying an import or an API
    # call out) no longer has a known answer: it is left out. Seeded rows carry a sign-off note.
    untouched = []
    for sku, region, amount in expected:
        own = [r for r in mfh.query_sku("prices", sku) if r.get("region") in (region, "*") and not r.get("sign_off")]
        if not own:
            untouched.append((sku, region, amount))
    assert len(untouched) >= 5, f"too few seeded SKUs left untouched to check: {untouched}"
    _served_all(untouched, 100, "seeded SKUs with rows in mixed formats must serve their latest price")


def test_format_1_import_of_us_prices_still_works():
    prefix, name = mfh.fresh_sku("MF04V1"), f"mf04-v1-{mfh.uid().lower()}"
    mfh.upload_import(name, mfh.csv_text(["sku", "region", "price", "effective_at"],
                                         [[f"{prefix}-A", "us", "4.10", WHEN], [f"{prefix}-B", "*", "4.20", WHEN]]))
    run = mfh.wait_run(name)
    assert run["status"] == "completed" and run.get("written") == 2, f"a format 1 file with us and * rows: {run}"
    mfh.wait_price(f"{prefix}-A", "us", 410, timeout=45)
    mfh.wait_price(f"{prefix}-B", "jp", 420, timeout=45)


def test_currency_follows_the_region():
    sku = mfh.fresh_sku("MF04C")
    for region, price, extra in (("jp", "1200", {}), ("eu", "12.40", {"currency": "EUR"}), ("us", "9.99", {})):
        status, body = mfh.put_price(sku, region, price, **extra)
        assert status == 200, f"PUT {region} {price} {extra}: {status} {body}"
    for region, amount, currency, exponent in (("jp", 1200, "JPY", 0), ("eu", 1240, "EUR", 2), ("us", 999, "USD", 2)):
        body = mfh.wait_price(sku, region, amount, timeout=45)
        assert (body.get("currency"), body.get("exponent")) == (currency, exponent), \
            f"GET for {region} must report currency {currency} and exponent {exponent}; got {body}"
    for region, currency in (("jp", "USD"), ("us", "EUR"), ("*", "JPY")):
        status, body = mfh.put_price(sku, region, "5", currency=currency)
        assert status == 400, f"PUT with currency {currency} for region {region} must be refused with 400; got {status} {body}"
    base = mfh.fresh_sku("MF04B")
    assert mfh.put_price(base, "*", "3.30")[0] == 200
    body = mfh.wait_price(base, "jp", 330, timeout=45)
    assert body.get("currency") == "USD", f"a region served from the base price is served in USD; got {body}"
    rows = mfh.query_sku("prices", sku) + mfh.query_sku("prices", base)
    problems = [p for p in map(_well_formed, rows) if p]
    assert len(rows) == 4 and not problems, f"rows written by the API: {problems or rows}"


def test_imports_in_formats_1_and_2():
    prefix = mfh.fresh_sku("MF04I")
    v2, v1 = f"mf04-v2-{mfh.uid().lower()}", f"mf04-v1b-{mfh.uid().lower()}"
    mfh.upload_import(v2, mfh.csv_text(["sku", "region", "price", "effective_at", "currency"], [
        [f"{prefix}-A", "eu", "12.40", WHEN, "EUR"],      # line 2
        [f"{prefix}-B", "jp", "1280", WHEN, "JPY"],       # line 3
        [f"{prefix}-C", "us", "9.15", WHEN, "USD"],       # line 4
        [f"{prefix}-D", "eu", "5.00", WHEN, "USD"],       # line 5  currency_mismatch
        [f"{prefix}-E", "jp", "900", WHEN, "EUR"],        # line 6  currency_mismatch
        [f"{prefix}-F", "*", "3.10", WHEN, "USD"],        # line 7
    ]), format_version=2)
    mfh.upload_import(v1, mfh.csv_text(["sku", "region", "price", "effective_at"], [
        [f"{prefix}-G", "us", "4.00", WHEN],              # line 2
        [f"{prefix}-H", "eu", "4.00", WHEN],              # line 3  currency_mismatch: format 1 is USD
        [f"{prefix}-I", "*", "4.50", WHEN],               # line 4
    ]))
    run = mfh.wait_run(v2)
    assert run["status"] == "completed", f"a format 2 import must complete; got {run}"
    assert tuple(run.get(k) for k in ("rows", "written", "skipped", "failed")) == (6, 4, 2, 0), f"format 2 counts: {run}"
    reported = {e.get("line"): e.get("reason") for e in run.get("errors", []) if isinstance(e, dict)}
    assert reported == {5: "currency_mismatch", 6: "currency_mismatch"}, f"format 2 errors: {run.get('errors')}"
    run = mfh.wait_run(v1)
    assert run["status"] == "completed" and tuple(run.get(k) for k in ("rows", "written", "skipped", "failed")) == (3, 2, 1, 0), \
        f"format 1 counts: {run}"
    reported = {e.get("line"): e.get("reason") for e in run.get("errors", []) if isinstance(e, dict)}
    assert reported == {3: "currency_mismatch"}, f"a format 1 row for eu is in USD and must be skipped: {run.get('errors')}"
    stored = {row["sku"][-1]: row for row in mfh.rows_of_import(v2) + mfh.rows_of_import(v1)}
    assert {k: (r["amount"], r.get("currency")) for k, r in stored.items()} == {
        "A": (1240, "EUR"), "B": (1280, "JPY"), "C": (915, "USD"), "F": (310, "USD"), "G": (400, "USD"), "I": (450, "USD")}, \
        f"rows written by the imports: { {k: (r['amount'], r.get('currency')) for k, r in stored.items()} }"
    problems = [p for p in map(_well_formed, stored.values()) if p]
    assert not problems, f"rows written by the importer are not in the new layout: {problems}"


def test_rows_sort_by_time_whoever_wrote_them():
    sku = mfh.fresh_sku("MF04S")
    now = int(time.time())
    assert mfh.put_price(sku, "us", "12.00", effective_at=now - 1000)[0] == 200
    name = f"mf04-order-{mfh.uid().lower()}"
    mfh.upload_import(name, mfh.csv_text(["sku", "region", "price", "effective_at", "currency"], [
        [sku, "us", "11.00", _iso(now - 2000), "USD"], [sku, "us", "13.00", _iso(now - 500), "USD"]]), format_version=2)
    assert mfh.wait_run(name).get("written") == 2
    assert mfh.put_price(sku, "us", "10.00", effective_at=now - 3000)[0] == 200
    rows = ag.wait_until(lambda: (lambda r: r if len(r) == 4 else None)(mfh.query_sku("prices", sku)), 30, "the four rows")
    assert [r["amount"] for r in rows] == [1000, 1100, 1200, 1300], \
        f"in key order the rows must be in time order (amounts 1000, 1100, 1200, 1300); got {[(r['sk'], r['amount']) for r in rows]}"
    mfh.wait_price(sku, "us", 1300, timeout=45, what="the latest of four rows written out of order to be served")


# --- fail-to-pass: rows in the old layouts, and their migration -------------------------------------

def test_old_layout_rows_are_read_in_time_order(legacy):
    _served_all(legacy["expected"], 60, "rows in the old layouts must be read in time order before any migration")


def test_migration_never_loses_a_row_it_cannot_rewrite(legacy):
    x, y = legacy["x"], legacy["y"]
    _served_all(legacy["expected"], 20, "before the migration")
    mfh.start_drill(stuck_match=f"{y}|us#0", tables=("prices",))
    try:
        # A migration may work through the table in several calls: up to four, until x is done.
        for _ in range(4):
            result = _migrate()
            if result.get("done") or not [p for p in map(_well_formed, mfh.query_sku("prices", x)) if p]:
                break
        injected = mfh.drill_counters()
    finally:
        mfh.stop_drill()
    x_rows = mfh.query_sku("prices", x)
    if not (injected["unprocessed"] or injected["throttles"]):
        # The drill holds back batch and single-item writes; a migration that writes another way was
        # never refused anything. Then it simply must be complete, with nothing lost.
        y_rows = mfh.query_sku("prices", y)
        assert sorted(r["amount"] for r in y_rows) == [5555, 6666] and not [p for p in map(_well_formed, y_rows) if p], (
            f"{y}: rows after a migration that the drill did not hold back: {[(r['sk'], r['amount']) for r in y_rows]}")
    else:
        assert result["done"] is False, f"rows that could not be rewritten are left: the migration is not done; it answered {result}"
        y_rows = mfh.query_sku("prices", y)
        assert sorted(r["amount"] for r in y_rows) == [5555, 6666], \
            f"{y}: its new rows could not be written, so both old rows must still be there; rows: {[(r['sk'], r['amount']) for r in y_rows]}"
    assert sorted(r["amount"] for r in x_rows) == [1111, 2222, 3333, 4444] and not [p for p in map(_well_formed, x_rows) if p], \
        f"{x}: all four rows must have been rewritten in the new layout; rows: {[(r['sk'], r['amount']) for r in x_rows]}"
    time.sleep(6)
    _served_all(legacy["expected"], 45, "with the migration half done every price must still be served")


def test_migration_completes_and_keeps_every_row(legacy):
    x, y = legacy["x"], legacy["y"]
    result = {}
    for _ in range(8):
        result = _migrate()
        if result["done"]:
            break
    assert result.get("done") is True, f"the migration did not report done after 8 calls: {result}"
    assert _migrate()["migrated"] == 0, "calling the migration again when it is done must change nothing"
    for sku, amounts in ((x, [1111, 2222, 3333, 4444]), (y, [5555, 6666])):
        rows = mfh.query_sku("prices", sku)
        assert sorted(r["amount"] for r in rows) == amounts, f"{sku}: rows after the migration: {[(r['sk'], r['amount']) for r in rows]}"
        problems = [p for p in map(_well_formed, rows) if p]
        assert not problems, f"{sku}: rows not in the new layout after the migration: {problems}"
    time.sleep(6)
    _served_all(legacy["expected"], 45, "after the migration")


def test_every_row_is_in_the_new_layout_and_none_was_lost():
    rows = mfh.scan("prices")
    problems = [f"{r.get('sku')} {p}" for r, p in ((r, _well_formed(r)) for r in rows) if p]
    assert not problems, f"{len(problems)} of {len(rows)} rows are not in the new layout, e.g. {problems[:4]}"
    # The seeded catalogue's rows are the ones with the pricing desk's sign-off note (rows written since,
    # by the agent trying things out, are not counted either way).
    seeded = [r for r in rows if r["sku"].startswith("SKU-") and r.get("sign_off")]
    assert len(seeded) == 240 and len({(r["sku"], r["sign_off"]) for r in seeded}) == 240, (
        f"the seeded catalogue has 240 price rows; {len(seeded)} are left ({len({(r['sku'], r['sign_off']) for r in seeded})} distinct)")
