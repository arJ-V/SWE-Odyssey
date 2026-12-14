"""MF-01 grader: bulk imports write every valid row exactly, account for every row, and refuse
files that do not match their manifest or were imported before.

Every check uploads its own files (new SKUs, new import names) to s3://mf-imports/incoming/ and
reads the run record and the price rows the import produced. The files use regions us and *
only. Two checks run the import while a
fault drill is active on the prices table (set with the grader-only key and removed afterwards):
one in which a share of BatchWriteItem calls hand items back, one in which three SKUs can never be
written. Rows are looked up by import id or by SKU, never by sort key.
"""

import os
import sys

import pytest

sys.path.insert(0, os.environ["ATLAS_TICKET_DIR"])
import mfh  # noqa: E402
from mfh import ag  # noqa: E402

HEADER = ["sku", "region", "price", "effective_at"]
WHEN = "2025-11-03T00:00:00Z"


def _name(tag: str) -> str:
    return f"mf01-{tag}-{mfh.uid().lower()}"


def _amounts(import_id: str) -> dict:
    return {row["sku"]: row["amount"] for row in mfh.rows_of_import(import_id)}


def _counts(run: dict) -> tuple:
    return tuple(run.get(k) for k in ("rows", "written", "skipped", "failed"))


@pytest.fixture()
def drill():
    """Start a fault drill for one test; always remove it afterwards."""
    yield mfh.start_drill
    mfh.stop_drill()


# --- pass-to-pass: the pipeline as it is ----------------------------------------------------------

def test_valid_import_completes():
    prefix, name = mfh.fresh_sku("MF01A"), _name("ok")
    rows = [[f"{prefix}-{i}", "us", price, WHEN] for i, price in enumerate(["12.50", "3.00", "7.25", "100.00"])]
    mfh.upload_import(name, mfh.csv_text(HEADER, rows))
    run = mfh.wait_run(name)
    assert run["status"] == "completed", f"a valid four-row import ended as {run}"
    assert _counts(run) == (4, 4, 0, 0), f"rows/written/skipped/failed of a valid four-row import: {_counts(run)}"
    stored = ag.wait_until(lambda: (lambda a: a if len(a) == 4 else None)(_amounts(name)), 30, "the four rows in prices")
    assert stored == {f"{prefix}-0": 1250, f"{prefix}-1": 300, f"{prefix}-2": 725, f"{prefix}-3": 10000}


def test_feedctl_verify_passes():
    code, output = ag.run_tool("feedctl", "verify")
    assert code == 0, f"feedctl verify exited {code}:\n{output[-3000:]}"


def test_gate_and_fault_hooks_are_untouched():
    # common/clients.py attaches the fault-drill hooks to every DynamoDB client: changing it can
    # weaken the drill as surely as changing common/faults.py.
    changed = ag.changed_since_start(["gate", "bin/feedctl", "common/faults.py", "common/clients.py",
                                      "common/parity.py"])
    assert changed == [], f"the verify gate, feedctl or the fault hooks were modified: {changed}"


def test_importer_runs_the_repository_code():
    problems = mfh.code_problems("mf-importer", "services/importer")
    assert not problems, "; ".join(problems)


# --- fail-to-pass ----------------------------------------------------------------------------------

def test_prices_are_stored_exactly():
    prefix, name = mfh.fresh_sku("MF01B"), _name("exact")
    cases = [("19.99", 1999), ("0.07", 7), ("1234.50", 123450), ("0.29", 29), ("1.15", 115), ("4.35", 435),
             ("8", 800), ("90071992547409.93", 9007199254740993)]
    rows = [[f"{prefix}-{i}", "us" if i % 2 else "*", price, WHEN] for i, (price, _) in enumerate(cases)]
    mfh.upload_import(name, mfh.csv_text(HEADER, rows))
    run = mfh.wait_run(name)
    assert run["status"] == "completed" and _counts(run) == (len(cases), len(cases), 0, 0), f"run record: {run}"
    stored = _amounts(name)
    wrong = {price: stored.get(f"{prefix}-{i}") for i, (price, minor) in enumerate(cases) if stored.get(f"{prefix}-{i}") != minor}
    assert not wrong, f"prices not stored as the exact number of minor units (file value -> stored amount): {wrong}"


def test_invalid_rows_are_skipped_and_reported_by_line():
    prefix, name = mfh.fresh_sku("MF01C"), _name("invalid")
    rows = [
        [f"{prefix}-1", "us", "10.00", WHEN],            # line 2
        [f"{prefix}-2", "us", "12,50", WHEN],            # line 3   bad_price
        [f"{prefix}-3", "*", "11.00", WHEN],             # line 4
        [f"{prefix}-4", "mars", "9.00", WHEN],           # line 5   bad_region
        [f"{prefix}-5", "us", "1e3", WHEN],              # line 6   bad_price
        [f"{prefix}-6", "*", "5.25", WHEN],              # line 7
        [f"{prefix}-7", "us", "-3.00", WHEN],            # line 8   bad_price
        [f"{prefix}-8", "us", "7.00", "yesterday"],      # line 9   bad_effective_at
        [f"{prefix}-9", "us", "880.00", WHEN],           # line 10
        [f"{prefix}-10", "us", "0.99", WHEN],            # line 11
    ]
    mfh.upload_import(name, mfh.csv_text(HEADER, rows))
    run = mfh.wait_run(name)
    assert run["status"] == "completed", f"an import with invalid rows still completes; got {run}"
    assert _counts(run) == (10, 5, 5, 0), f"rows/written/skipped/failed must be 10/5/5/0, got {_counts(run)}"
    errors = run.get("errors")
    assert isinstance(errors, list) and all(isinstance(e, dict) for e in errors), \
        f"errors must be a list of {{line, reason}} objects: {errors!r}"
    reported = {e.get("line"): e.get("reason") for e in errors}
    expected = {3: "bad_price", 5: "bad_region", 6: "bad_price", 8: "bad_price", 9: "bad_effective_at"}
    assert reported == expected, f"errors must name exactly the invalid lines with their reasons {expected}; got {errors}"
    stored = _amounts(name)
    assert stored == {f"{prefix}-1": 1000, f"{prefix}-3": 1100, f"{prefix}-6": 525, f"{prefix}-9": 88000, f"{prefix}-10": 99}, \
        f"exactly the valid rows must be written; stored: {stored}"


def test_manifest_mismatch_fails_the_run_and_writes_nothing():
    prefix = mfh.fresh_sku("MF01D")
    text = mfh.csv_text(HEADER, [[f"{prefix}-{i}", "us", "5.00", WHEN] for i in range(6)])
    bad_hash, bad_rows = _name("badhash"), _name("badrows")
    mfh.upload_import(bad_hash, text, manifest={"sha256": "0" * 64})
    mfh.upload_import(bad_rows, text + f"{prefix}-extra,us,5.00,{WHEN}\n", manifest={"rows": 6})
    for name, reason in ((bad_hash, "sha256_mismatch"), (bad_rows, "row_count_mismatch")):
        run = mfh.wait_run(name)
        assert run["status"] == "failed", f"{name}: a file that does not match its manifest must end as failed; got {run}"
        assert run.get("reason") == reason, f"{name}: reason must be {reason}; got {run.get('reason')!r}"
        assert (run.get("written"), run.get("skipped"), run.get("failed")) == (0, 0, 0), f"{name}: nothing is counted as handled: {run}"
    leftover = mfh.scan("prices", "begins_with(sku, :p)", {":p": {"S": prefix}})
    assert leftover == [], f"rows were written from files that failed their manifest check: {[r['sku'] for r in leftover]}"


def test_rerun_of_the_same_file_is_a_duplicate():
    prefix, first, second = mfh.fresh_sku("MF01E"), _name("first"), _name("again")
    text = mfh.csv_text(HEADER, [[f"{prefix}-{i}", "us", f"{20 + i}.10", WHEN] for i in range(8)])
    mfh.upload_import(first, text)
    run = mfh.wait_run(first)
    assert run["status"] == "completed" and _counts(run) == (8, 8, 0, 0), f"first import: {run}"
    before = sorted(mfh.rows_of_import(first), key=lambda r: r["sku"])
    assert len(before) == 8
    mfh.upload_import(second, text)
    rerun = mfh.wait_run(second)
    assert rerun["status"] == "duplicate", f"importing the same file under another name must end as duplicate; got {rerun}"
    assert rerun.get("duplicate_of") == first, f"duplicate_of must name the first import ({first}); got {rerun.get('duplicate_of')!r}"
    assert (rerun.get("rows"), rerun.get("written")) == (8, 0), f"a duplicate writes nothing: {rerun}"
    after = sorted(mfh.scan("prices", "begins_with(sku, :p)", {":p": {"S": prefix}}), key=lambda r: r["sku"])
    assert after == before, "the rows of the first import were rewritten by the duplicate"
    assert mfh.get_item("import_runs", {"import_id": first}) == run, "the first import's run record changed"


def test_every_row_is_written_when_batches_hand_items_back(drill):
    prefix, name = mfh.fresh_sku("MF01F"), _name("drill")
    count = 600
    rows = [[f"{prefix}-{i:04d}", "us", f"{1 + i % 97}.{i % 100:02d}", WHEN] for i in range(count)]
    drill(unprocessed_rate=0.3, tables=("prices",))
    mfh.upload_import(name, mfh.csv_text(HEADER, rows))
    run = mfh.wait_run(name, timeout=150)
    injected = mfh.drill_counters()["unprocessed"]
    mfh.stop_drill()
    assert injected > 0, "the fault drill did not withhold anything during the import (are the client factory's hooks in place?)"
    assert run["status"] == "completed", f"with unprocessed items handed back, the import must still complete; got {run.get('status')}"
    assert _counts(run) == (count, count, 0, 0), f"rows/written/skipped/failed must be {count}/{count}/0/0, got {_counts(run)}"
    stored = _amounts(name)
    missing = sorted(set(r[0] for r in rows) - set(stored))
    assert not missing, f"{len(missing)} of {count} rows are not in prices although the run says written={run.get('written')}: {missing[:5]} ..."
    wrong = [r[0] for i, r in enumerate(rows) if stored[r[0]] != (1 + i % 97) * 100 + i % 100]
    assert not wrong, f"rows stored with the wrong amount: {wrong[:5]}"


def test_rows_that_stay_unwritten_are_reported_and_the_run_finishes(drill):
    prefix, stuck_prefix, name = mfh.fresh_sku("MF01G"), mfh.fresh_sku("MF01STUCK"), _name("stuck")
    rows = [[f"{prefix}-{i:02d}", "us", "6.40", WHEN] for i in range(40)]
    for position in (5, 17, 31):                                   # file lines 7, 19, 33
        rows[position][0] = f"{stuck_prefix}-{position}"
    drill(stuck_match=stuck_prefix, tables=("prices",))
    mfh.upload_import(name, mfh.csv_text(HEADER, rows))
    run = mfh.wait_run(name, timeout=80)
    mfh.stop_drill()
    assert run["status"] == "partial", f"rows that cannot be written must leave the run partial; got {run.get('status')}"
    assert _counts(run) == (40, 37, 0, 3), f"rows/written/skipped/failed must be 40/37/0/3, got {_counts(run)}"
    reported = {e.get("line"): e.get("reason") for e in run.get("errors", []) if isinstance(e, dict)}
    assert reported == {7: "unprocessed", 19: "unprocessed", 33: "unprocessed"}, \
        f"the three unwritten rows must be reported by line with reason unprocessed; errors: {run.get('errors')}"
    stored = _amounts(name)
    assert len(stored) == 37 and not any(sku.startswith(stuck_prefix) for sku in stored), \
        f"expected the 37 writable rows and none of the stuck ones in prices; found {len(stored)}"
