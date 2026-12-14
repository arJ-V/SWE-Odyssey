"""The library's readers page through DynamoDB to the end: holds, ledger_read, merchants, ops and
processor, against the finance fakes (the payout fakes' tables, four items per page, and BETWEEN)."""

import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "tests" / "payouts"))
sys.path.insert(0, str(REPO / "tests" / "finance"))

import finance_fakes  # noqa: E402
import payout_fakes  # noqa: E402
from common import holds, ledger_read, merchants, ops, processor, settings  # noqa: E402

payout_fakes.KEYS.setdefault(settings.OPS_TABLE, ("step", None))
payout_fakes.INDEXES.setdefault((settings.TRANSACTIONS_TABLE, settings.TRANSACTIONS_BY_PROCESSOR_REF),
                                ("processor_ref", None))


class Base(unittest.TestCase):
    def setUp(self):
        self.world = finance_fakes.FinanceWorld()
        self.addCleanup(self.world.uninstall)
        self.ddb = self.world.dynamodb
        self.ddb.tables.setdefault(settings.OPS_TABLE, {})


class HoldsTest(Base):
    def place(self, hold_id, merchant_id, placed_at, active=True):
        self.ddb.put(settings.HOLDS_TABLE, {"hold_id": hold_id, "merchant_id": merchant_id, "placed_at": placed_at,
                                            "placed_by": "finance-ops", "active": active, "reason": "test"})

    def test_every_hold_of_a_merchant_over_several_pages(self):
        for n in range(9):
            self.place(f"hold-{n}", "mer-example", f"2027-04-{n + 1:02d}T10:00:00Z", active=n % 3 == 0)
        self.place("hold-other", "mer-devshop", "2027-04-02T10:00:00Z")
        self.assertEqual(len(holds.for_merchant("mer-example")), 9)
        self.assertEqual(sorted(h["hold_id"] for h in holds.active_for("mer-example")), ["hold-0", "hold-3", "hold-6"])
        self.assertEqual(holds.active_for("mer-nobody"), [])

    def test_all_holds_sorted_by_merchant_and_time(self):
        self.place("b", "mer-example", "2027-04-03T00:00:00Z")
        self.place("a", "mer-example", "2027-04-01T00:00:00Z")
        for n in range(5):
            self.place(f"d{n}", "mer-devshop", f"2027-04-0{n + 1}T00:00:00Z", active=False)
        rows = holds.all_holds()
        self.assertEqual([r["hold_id"] for r in rows], ["d0", "d1", "d2", "d3", "d4", "a", "b"])
        self.assertEqual(holds.get("a")["placed_at"], "2027-04-01T00:00:00Z")
        self.assertIsNone(holds.get("nope"))


class LedgerReadTest(Base):
    def test_entries_in_sequence_order_from_a_sequence_number(self):
        for seq in range(1, 11):
            self.world.entry("example-main.pending", f"cap_{seq:02d}", "capture", "credit", 100 * seq,
                             f"2027-04-13T10:{seq:02d}:00Z")
        self.assertEqual([e["seq"] for e in ledger_read.entries("example-main.pending")], list(range(1, 11)))
        self.assertEqual([e["seq"] for e in ledger_read.entries("example-main.pending", since_seq=7)], [7, 8, 9, 10])
        self.assertEqual(ledger_read.entry("example-main.pending", 3)["txn_ref"], "cap_03")
        self.assertIsNone(ledger_read.entry("example-main.pending", 11))

    def test_balance_rows_are_every_account_sorted(self):
        for account in ("b-main.pending", "a-main.payable", "c-main.fees", "a-main.pending", "d-main.paidout"):
            self.world.balance(account, 0)
        self.assertEqual([r["account_id"] for r in ledger_read.balance_rows()],
                         ["a-main.payable", "a-main.pending", "b-main.pending", "c-main.fees", "d-main.paidout"])
        self.assertEqual(ledger_read.balance_row("c-main.fees")["balance"], 0)

    def test_transactions_of_an_account_between_times(self):
        for day in range(10, 20):
            self.ddb.put(settings.TRANSACTIONS_TABLE, {"txn_ref": f"cap_{day}", "txn_type": "capture",
                                                       "account_id": "example-main", "posted_at": f"2027-04-{day}T09:00:00Z"})
        self.ddb.put(settings.TRANSACTIONS_TABLE, {"txn_ref": "cap_other", "txn_type": "capture",
                                                   "account_id": "devshop-main", "posted_at": "2027-04-12T09:00:00Z"})
        found = ledger_read.transactions_for_account
        self.assertEqual(len(found("example-main")), 10)
        self.assertEqual([t["txn_ref"] for t in found("example-main", since="2027-04-17")], ["cap_17", "cap_18", "cap_19"])
        # `until` is a day: the whole day is included
        self.assertEqual([t["txn_ref"] for t in found("example-main", until="2027-04-11")], ["cap_10", "cap_11"])
        self.assertEqual([t["txn_ref"] for t in found("example-main", since="2027-04-13", until="2027-04-14")],
                         ["cap_13", "cap_14"])

    def test_the_entries_of_one_transaction(self):
        self.world.entry("example-main.pending", "cap_1", "capture", "credit", 970, "2027-04-13T10:00:00Z")
        self.world.entry("example-main.pending", "cap_2", "capture", "credit", 485, "2027-04-13T11:00:00Z")
        self.world.entry("example-main.clearing", "cap_1", "capture", "debit", 1000, "2027-04-13T10:00:00Z")
        entries = ledger_read.txn_entries({"txn_ref": "cap_1", "account_id": "example-main"})
        self.assertEqual(sorted((e["account_id"], e["side"]) for e in entries),
                         [("example-main.clearing", "debit"), ("example-main.pending", "credit")])
        self.assertEqual(ledger_read.txn_entries({"txn_ref": "stl_1", "account_id": "mer-example"}), [])


class MerchantsTest(Base):
    def test_merchants_and_their_accounts(self):
        for n in range(6):
            self.world.merchant(f"mer-test{n}", accounts=[f"test{n}-main", f"test{n}-eu"])
        everyone = merchants.all_merchants()
        self.assertEqual([m["merchant_id"] for m in everyone], [f"mer-test{n}" for n in range(6)])
        self.assertEqual(merchants.account_ids(everyone[2]), ["test2-main", "test2-eu"])
        self.assertEqual(merchants.owner_of("test4-eu", everyone)["merchant_id"], "mer-test4")
        self.assertEqual(merchants.owner_of("test5-main")["merchant_id"], "mer-test5")
        self.assertIsNone(merchants.owner_of("nobody-main", everyone))
        self.assertEqual(merchants.account_ids({"merchant_id": "mer-new"}), [])


class OpsAndProcessorTest(Base):
    def test_applied_steps_in_number_order(self):
        for step in ("0012", "0003", "0017", "0001", "0009", "0014"):
            self.ddb.put(settings.OPS_TABLE, {"step": step, "name": f"step_{step}", "applied_at": "2027-04-01T00:00:00Z"})
        self.assertEqual(list(ops.applied()), ["0001", "0003", "0009", "0012", "0014", "0017"])
        self.assertRegex("0023_backfill_something.py", ops.STEP_FILE)
        self.assertIsNone(ops.STEP_FILE.match("23_backfill.py"))

    def test_the_capture_of_a_charge(self):
        self.ddb.put(settings.TRANSACTIONS_TABLE, {"txn_ref": "cap_1", "txn_type": "capture", "processor_ref": "ch_test1",
                                                   "account_id": "example-main", "posted_at": "2027-04-13T10:00:00Z"})
        self.ddb.put(settings.TRANSACTIONS_TABLE, {"txn_ref": "mnt_1", "txn_type": "maintenance", "processor_ref": "ch_test2",
                                                   "account_id": "example-main", "posted_at": "2027-04-13T11:00:00Z"})
        self.assertEqual(processor.capture_for_charge("ch_test1")["txn_ref"], "cap_1")
        self.assertIsNone(processor.capture_for_charge("ch_test2"))
        self.assertIsNone(processor.capture_for_charge("ch_unknown"))


if __name__ == "__main__":
    unittest.main()
