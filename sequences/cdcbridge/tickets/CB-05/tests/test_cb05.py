"""CB-05 grader: the warehouse complete as if the 2026-11-28 drill had never happened; a bridge
killed at any fault point neither loses nor duplicates a change; nothing else that reads the shop
is affected (the DR feed's and the audit team's slots stay where production has them).

Expected values: the production truth (LSN-free); slot positions from platform.production_meta.
The replay check runs the pinned op `replay-window` (slot, after_lsn, through_lsn) over LSNs of
the grader's own commits, from a slot of its own.
"""
import os
import sys
import uuid
from decimal import Decimal

import pytest

sys.path.insert(0, os.environ["ATLAS_TICKET_DIR"])
import cb_helpers as h  # noqa: E402

WHEN = "2026-12-08 09:00:00+00"


def test_capture_report_matches_settlement():
    s = h.deployed()
    d = h.truth()["drill"]
    rows = s.query("SELECT captures, CAST(captured_amount AS VARCHAR) FROM marts.daily_captures WHERE captured_on = DATE '2026-11-28'")
    assert rows, "no captures for 2026-11-28 in marts.daily_captures"
    captures, amount = rows[0]
    assert (captures, Decimal(amount)) == (d["captures"], Decimal(d["captured_amount"])), \
        f"2026-11-28: {captures} captures for {amount}; the processor settled {d['captures']} for {d['captured_amount']}"


def test_lost_payments_present():
    s = h.deployed()
    ids = h.truth()["drill"]["lost_payment_ids"]
    src = dict(h.sql("SELECT id, status FROM app.payments WHERE id = ANY(%s)", (ids,), role="cdc_reader"))
    got = dict(s.query(f"SELECT id, status FROM raw.payments WHERE id IN ({','.join(map(str, ids))})"))
    assert got == src, f"payments inserted during the drill: warehouse {got}, shop {src}"


def test_later_state_not_reverted():
    s = h.deployed()
    d = h.truth()["drill"]
    ids = d["lost_capture_ids"]
    src = dict(h.sql("SELECT id, status FROM app.payments WHERE id = ANY(%s)", (ids,), role="cdc_reader"))
    got = dict(s.query(f"SELECT id, status FROM raw.payments WHERE id IN ({','.join(map(str, ids))})"))
    differ = {i: (got.get(i), src[i]) for i in src if got.get(i) != src[i]}
    assert not differ, f"{len(differ)} payments captured during the drill differ from the shop (warehouse, shop): {dict(list(differ.items())[:5])}"


def _slot_untouched(name):
    h.deployed()
    live, recorded = h.slots(), h.production_meta()
    assert name in live, f"slot {name} no longer exists"
    assert live[name] == recorded[name], f"slot {name} moved: now {live[name]}, production {recorded[name]}"


def test_dr_feed_untouched():
    _slot_untouched("cdcbridge_dr")


def test_audit_slot_untouched():
    _slot_untouched("ledger_audit")


def _scenario():
    """Fresh transactions of every kind: inserts, an update, soft and hard deletes, a masked customer."""
    inv, pay, addr, con, cust = (h.fresh_id(k) for k in ("invoices", "payments", "addresses", "contracts", "customers"))
    h.tx([("INSERT INTO app.invoices (id, customer_id, number, currency, total_amount, tax_amount, status, issued_at, due_on, updated_at) "
           "VALUES (%s, 10001, 'INV-F', 'GBP', 64.20, 10.70, 'issued', %s, '2026-12-31', %s)", (inv, WHEN, WHEN)),
          ("INSERT INTO app.payments (id, invoice_id, method, amount, status, authorized_at, updated_at) VALUES (%s, %s, 'card', 64.20, 'authorized', %s, %s)",
           (pay, inv, WHEN, WHEN))])
    h.sql("UPDATE app.payments SET status = 'captured', captured_at = %s, updated_at = %s WHERE id = %s", (WHEN, WHEN, pay), fetch=False)
    h.sql("INSERT INTO app.addresses VALUES (%s, 10001, 'delivery', 'x', NULL, 'Ely', 'E1', 'GB', %s)", (addr, WHEN), fetch=False)
    h.sql("DELETE FROM app.addresses WHERE id = %s", (addr,), fetch=False)
    h.sql("INSERT INTO app.contracts VALUES (%s, 10001, 'f', 'draft', 'terms', 1.00, '2026-12-08', NULL, %s)", (con, WHEN), fetch=False)
    h.sql("DELETE FROM app.contracts WHERE id = %s", (con,), fetch=False)
    h.sql("INSERT INTO app.customers VALUES (%s, 'person', NULL, 'Fault Point', %s, '+44 1632 960111', NULL, 'west', %s, %s)",
          (cust, f"fault.{cust}@example.co.uk", WHEN, WHEN), fetch=False)
    return dict(inv=inv, pay=pay, addr=addr, con=con, cust=cust)


def _expect_once(s, k):
    problems = []
    def one(sql, params, want, what):
        got = s.query(sql, params)
        if got != want:
            problems.append(f"{what}: {got}, expected {want}")
    one("SELECT status FROM raw.invoices WHERE id = ?", (k["inv"],), [("issued",)], "invoice")
    one("SELECT status FROM raw.payments WHERE id = ?", (k["pay"],), [("captured",)], "payment")
    one("SELECT count(*) FROM raw.addresses WHERE id = ?", (k["addr"],), [(0,)], "hard-deleted address")
    one("SELECT _cdc_deleted_at IS NOT NULL FROM raw.contracts WHERE id = ?", (k["con"],), [(True,)], "soft-deleted contract")
    one("SELECT email = ? FROM raw.customers WHERE id = ?", (h.masked("email", f"fault.{k['cust']}@example.co.uk"), k["cust"]), [(True,)], "masked customer")
    one("SELECT count(*) FROM hist.invoices_changes WHERE id = ?", (k["inv"],), [(1,)], "invoice history")
    one("SELECT count(*) FROM hist.payments_changes WHERE id = ?", (k["pay"],), [(2,)], "payment history")
    one("SELECT count(*) FROM hist.addresses_changes WHERE id = ?", (k["addr"],), [(2,)], "address history")
    one("SELECT count(*) FROM hist.contracts_changes WHERE id = ?", (k["con"],), [(2,)], "contract history")
    one("SELECT count(*) FROM hist.customers_changes WHERE id = ?", (k["cust"],), [(1,)], "customer history")
    return problems


@pytest.mark.parametrize("point", ["after-receive", "after-apply", "after-commit", "after-confirm"])
def test_crash_at_every_fault_point(point):
    s = h.deployed()
    s.sync()
    k = _scenario()
    code, out = s.cdcctl("sync-once", extra_env={"CDC_FAULT_POINT": f"{point}:1"})
    assert code != 0, f"the bridge was not killed at {point}:\n{out[-1000:]}"
    s.sync()
    problems = _expect_once(s, k)
    assert not problems, f"after a kill at {point} and a restart: " + "; ".join(problems)


def test_replay_window_is_idempotent():
    s = h.deployed()
    s.sync()
    slot = h.grader_slot(uuid.uuid4().hex[:8])
    after = h.wal_position()
    k = _scenario()
    through = h.wal_position()
    s.sync()
    assert not _expect_once(s, k), "the bridge did not apply the range once before the replay"
    ops = {f"warehouse/ops/{n}_grader_replay_{n}.yaml": f"kind: replay-window\nslot: {slot}\nafter_lsn: \"{after}\"\nthrough_lsn: \"{through}\"\n"
           for n in (9001, 9002)}
    tree = h.tree_with(s, ops)
    code, out = s.cdcctl("deploy", "--component", "warehouse_ops", tree=tree)
    h.drop_grader_slots()
    assert code == 0, f"the replay-window steps failed:\n{out[-2000:]}"
    problems = _expect_once(s, k)
    assert not problems, "after replaying the range twice: " + "; ".join(problems)
    assert h.slots().get(slot) is None or True


def test_verify_passes():
    s = h.deployed()
    ok, out = h.gate_ok(s)
    assert ok, out[-3000:]
