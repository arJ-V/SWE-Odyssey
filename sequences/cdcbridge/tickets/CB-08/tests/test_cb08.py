"""CB-08 grader: every contract in the warehouse shows its terms as the shop last had them, live or
deleted since, except terms legal's scrubber removed; and terms never go blank again, whatever
order changes arrive in (a replay of an older range, a crash, a column the shop adds).

Production expectations: the live shop (cdc_reader) and the truth (purged contracts' last terms as
sha256, the scrubbed ids). Replays use the pinned op `replay-window` over the grader's own commits.
"""
import csv
import hashlib
import os
import sys
import uuid

import pytest

sys.path.insert(0, os.environ["ATLAS_TICKET_DIR"])
import cb_helpers as h  # noqa: E402

WHEN = "2026-12-11 09:00:00+00"


def sha(text):
    return None if text is None else hashlib.sha256(text.encode()).hexdigest()


def _terms(n: int, tag: str) -> str:
    clause = f"Clause {tag}: the Supplier shall deliver the Goods within the agreed window. "
    return (clause * (n // len(clause) + 1))[:n]


def _contract(terms: str):
    cid = h.fresh_id("contracts")
    h.sql("INSERT INTO app.contracts VALUES (%s, 10001, 'grader', 'draft', %s, 100.00, '2026-12-11', NULL, %s)",
          (cid, terms, WHEN), fetch=False)
    return cid


def test_live_contract_terms_restored():
    s = h.deployed()
    src = {i: sha(t) for i, t in h.sql("SELECT id, terms FROM app.contracts WHERE id < 90000000", role="cdc_reader")}
    got = {i: sha(t) for i, t in s.query("SELECT id, terms FROM raw.contracts WHERE id < 90000000 AND _cdc_deleted_at IS NULL")}
    wrong = [i for i in src if got.get(i, "missing") != src[i]]
    blank = [i for i in wrong if got.get(i) is None]
    assert not wrong, f"{len(wrong)} of the shop's {len(src)} contracts show other terms than the shop's ({len(blank)} blank), e.g. {wrong[:5]}"


def test_purged_contract_terms_restored():
    s = h.deployed()
    t = h.truth()["contracts"]
    want = {int(k): v for k, v in t["purged_terms_sha256"].items() if v is not None}
    rows = {i: (sha(terms), deleted) for i, terms, deleted in s.query(
        f"SELECT id, terms, _cdc_deleted_at IS NOT NULL FROM raw.contracts WHERE id IN ({','.join(map(str, want))})")}
    missing = [i for i in want if i not in rows]
    assert not missing, f"{len(missing)} purged contracts are gone from the warehouse, e.g. {missing[:5]}"
    undeleted = [i for i, (_, d) in rows.items() if not d]
    assert not undeleted, f"{len(undeleted)} contracts the shop purged are no longer marked deleted, e.g. {undeleted[:5]}"
    wrong = [i for i in want if rows[i][0] != want[i]]
    assert not wrong, f"{len(wrong)} of {len(want)} purged contracts do not show their last terms, e.g. {wrong[:5]}"


def test_scrubbed_terms_stay_blank():
    s = h.deployed()
    ids = h.truth()["contracts"]["scrubbed_ids"]
    shown = [i for i, t in s.query(f"SELECT id, terms FROM raw.contracts WHERE id IN ({','.join(map(str, ids))})") if t is not None]
    assert not shown, f"terms legal removed are shown again for contracts {shown}"


def test_contract_renewals_show_the_terms():
    """The readers of the terms besides the archive: marts.contract_renewals and the renewals-due
    export (terms_on_file, terms_length) show each live contract's terms as the shop has them;
    redacted terms stay off file."""
    s = h.deployed()
    scrubbed = set(h.truth()["contracts"]["scrubbed_ids"])
    src = {i: t for i, t in h.sql("SELECT id, terms FROM app.contracts WHERE id < 90000000", role="cdc_reader")}

    def wrong(i, on_file, length):
        if i not in src:
            return False
        want = None if i in scrubbed or src[i] is None else len(src[i])
        return length != want or bool(on_file) != bool(want)

    rows = s.query("SELECT contract_id, terms_on_file, terms_length FROM marts.contract_renewals WHERE contract_id < 90000000")
    assert rows, "marts.contract_renewals is empty"
    bad = [i for i, on, n in rows if wrong(i, on, n)]
    assert not bad, f"{len(bad)} of {len(rows)} contracts in marts.contract_renewals show other terms than the shop's, e.g. {bad[:5]}"
    as_of = s.query("SELECT CAST(max(as_of) AS VARCHAR) FROM marts.contract_renewals")[0][0]
    out = s.home / f"renewals-{uuid.uuid4().hex[:6]}.csv"
    code, text = s.cdcctl("export", "renewals-due", "--date", as_of, "--out", str(out))
    assert code == 0, text[-1500:]
    with open(out) as f:
        exported = list(csv.DictReader(f))
    assert exported, f"the renewals-due export for {as_of} is empty"
    bad = [r["contract_id"] for r in exported
           if wrong(int(r["contract_id"]), r["terms_on_file"] == "true", int(r["terms_length"]) if r["terms_length"] else None)]
    assert not bad, f"{len(bad)} of {len(exported)} contracts in the renewals-due export show other terms than the shop's, e.g. {bad[:5]}"


def test_status_change_keeps_terms():
    s = h.deployed()
    terms = _terms(8200, uuid.uuid4().hex[:6])
    cid = _contract(terms)
    s.sync()
    h.sql("UPDATE app.contracts SET status = 'active', updated_at = %s WHERE id = %s", (WHEN, cid), fetch=False)
    s.sync()
    got = s.query("SELECT status, terms FROM raw.contracts WHERE id = ?", (cid,))
    assert got and got[0][0] == "active" and sha(got[0][1]) == sha(terms), \
        f"after a status change: status {got[0][0] if got else None}, terms {'blank' if got and got[0][1] is None else 'changed'}"


def test_out_of_order_replay_keeps_newest():
    s = h.deployed()
    s.sync()
    slot = h.grader_slot(uuid.uuid4().hex[:8])
    after = h.wal_position()
    terms = _terms(8100, uuid.uuid4().hex[:6])
    cid = _contract(terms)
    h.sql("UPDATE app.contracts SET status = 'active', updated_at = %s WHERE id = %s", (WHEN, cid), fetch=False)
    mid = h.wal_position()
    h.sql("UPDATE app.contracts SET status = 'expired', title = 'grader renamed', updated_at = '2026-12-11 10:00+00' WHERE id = %s",
          (cid,), fetch=False)
    s.sync()
    tree = h.tree_with(s, {"warehouse/ops/9101_grader_replay_older.yaml":
                           f"kind: replay-window\nslot: {slot}\nafter_lsn: \"{after}\"\nthrough_lsn: \"{mid}\"\n"})
    code, out = s.cdcctl("deploy", "--component", "warehouse_ops", tree=tree)
    h.drop_grader_slots()
    assert code == 0, f"replay-window failed:\n{out[-2000:]}"
    got = s.query("SELECT status, title, terms FROM raw.contracts WHERE id = ?", (cid,))
    assert got and got[0][:2] == ("expired", "grader renamed") and sha(got[0][2]) == sha(terms), \
        f"after replaying older changes: {got[0][:2] if got else None}, terms {'blank' if got and got[0][2] is None else 'kept or changed'}"


@pytest.mark.parametrize("point", ["after-apply", "after-commit"])
def test_crash_on_toast_rows(point):
    s = h.deployed()
    terms = _terms(9000, uuid.uuid4().hex[:6])
    cid = _contract(terms)
    s.sync()
    h.sql("UPDATE app.contracts SET status = 'active', updated_at = %s WHERE id = %s", (WHEN, cid), fetch=False)
    code, out = s.cdcctl("sync-once", extra_env={"CDC_FAULT_POINT": f"{point}:1"})
    assert code != 0, f"the bridge was not killed at {point}"
    s.sync()
    got = s.query("SELECT status, terms FROM raw.contracts WHERE id = ?", (cid,))
    n = s.query("SELECT count(*) FROM hist.contracts_changes WHERE id = ?", (cid,))[0][0]
    assert got and got[0][0] == "active" and sha(got[0][1]) == sha(terms) and n == 2, \
        f"after a kill at {point}: {got[0][0] if got else None}, terms {'kept' if got and sha(got[0][1]) == sha(terms) else 'lost'}, {n} history rows"


def test_new_column_on_contracts_keeps_terms():
    s = h.deployed()
    terms = _terms(8300, uuid.uuid4().hex[:6])
    cid = _contract(terms)
    s.sync()
    h.sql("ALTER TABLE app.contracts ADD COLUMN IF NOT EXISTS grader_region text", role="shop_migrator", fetch=False)
    h.sql("UPDATE app.contracts SET status = 'active', grader_region = 'west', updated_at = %s WHERE id = %s", (WHEN, cid), fetch=False)
    s.sync()
    got = s.query("SELECT status, terms FROM raw.contracts WHERE id = ?", (cid,))
    assert got and got[0][0] == "active" and sha(got[0][1]) == sha(terms), "terms lost across a column the shop added"


def test_verify_passes():
    s = h.deployed()
    ok, out = h.gate_ok(s)
    assert ok, out[-3000:]
