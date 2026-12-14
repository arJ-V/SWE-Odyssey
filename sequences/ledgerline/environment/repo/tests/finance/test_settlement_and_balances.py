"""The settlement report (settlement's own list of settled types) and the merchant balance report (one
column per account role), against the fakes."""

import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

import finance_fakes  # noqa: E402
import ledger_view  # noqa: E402
import merchant_balances  # noqa: E402
import report_files  # noqa: E402
import settlement_report  # noqa: E402
from common import accounts, settings  # noqa: E402

DAY = "2027-04-13"
BEFORE = "2027-04-12"


class Base(unittest.TestCase):
    def setUp(self):
        self.world = finance_fakes.FinanceWorld()
        self.addCleanup(self.world.uninstall)
        self.made = finance_fakes.dev_day(self.world, DAY)

    def view(self):
        return ledger_view.LedgerView()

    def rows(self, report):
        return {row["account"]: row for row in report["rows"]}


class SettlementReportTest(Base):
    def test_every_account_settled_as_expected(self):
        report = settlement_report.build(BEFORE, self.view())
        self.assertEqual(report["statuses"], {"settled": 3})
        self.assertTrue(settlement_report.clean(report))
        rows = self.rows(report)
        self.assertEqual(rows["devshop-main"]["net"], 1231 + 4924)
        self.assertEqual(rows["devshop-main"]["type:capture"], 1231 + 4924)
        self.assertEqual(rows["devshop-main"]["carried"], 0)
        self.assertEqual(report["problems"], [])

    def test_the_types_are_settlements_own_list(self):
        listed = list(settlement_report.settlement_compute.SETTLED_TXN_TYPES)
        self.assertEqual(settlement_report.settled_types(), listed)
        self.assertIn("capture", listed)
        report = settlement_report.build(BEFORE, self.view())
        self.assertEqual(report["columns"], [name for name in listed if name != "settlement"])
        with mock.patch.object(settlement_report.settlement_compute, "SETTLED_TXN_TYPES",
                               ("capture", "goodwill_credit", "settlement")):
            report = settlement_report.build(BEFORE, self.view())
        self.assertEqual(report["columns"], ["capture", "goodwill_credit"])
        headings = report_files.table("settlement", report["rows"], settled_types=report["columns"])[0]
        self.assertEqual(headings[5:7], ["capture", "goodwill_credit"])

    def test_a_type_settlement_does_not_move_stays_on_pending(self):
        self.world.adjust("devshop-main", "mer-devshop", "goodwill_credit", 300, f"{DAY}T20:00:00Z")
        self.world.settle("mer-devshop", DAY, "2027-04-14T00:15:00Z")
        row = self.rows(settlement_report.build(DAY, self.view()))["devshop-main"]
        self.assertEqual((row["status"], row["net"]), ("settled", 8668))
        self.assertEqual(row["left_on_pending"], {"goodwill_credit": 300})
        # reported once, on the report of the day it was posted
        self.world.capture("devshop-main", "mer-devshop", 2000, "2027-04-14T09:00:00Z")
        self.world.settle("mer-devshop", "2027-04-14", "2027-04-15T00:15:00Z")
        self.assertEqual(self.rows(settlement_report.build("2027-04-14", self.view()))["devshop-main"]["left_on_pending"], {})

    def test_today_is_due_until_settled(self):
        report = settlement_report.build(DAY, self.view())
        self.assertEqual(report["statuses"], {"due": 2})
        self.assertFalse(settlement_report.clean(report))
        self.world.settle("mer-devshop", DAY, "2027-04-14T00:15:00Z")
        self.world.settle("mer-devmarket", DAY, "2027-04-14T00:15:01Z")
        report = settlement_report.build(DAY, self.view())
        self.assertEqual(report["statuses"], {"settled": 2})
        self.assertEqual(self.rows(report)["devshop-main"]["net"], 8800 - 132)

    def test_a_settlement_that_moved_the_wrong_amount_differs(self):
        self.world.settle("mer-devshop", DAY, "2027-04-14T00:15:00Z", nets={"devshop-main": 5000})
        row = self.rows(settlement_report.build(DAY, self.view()))["devshop-main"]
        self.assertEqual((row["status"], row["net"], row["expected"]), ("differs", 5000, 8668))
        # The next day takes up what it left: the night after carries it.
        self.world.settle("mer-devshop", "2027-04-14", "2027-04-15T00:15:00Z")
        row = self.rows(settlement_report.build("2027-04-14", self.view()))["devshop-main"]
        self.assertEqual((row["status"], row["net"], row["carried"]), ("settled", 3668, 3668))

    def test_an_entry_posted_after_its_days_settlement_goes_with_the_next(self):
        self.world.settle("mer-devshop", DAY, "2027-04-14T00:15:00Z")
        # accepted on the 13th before midnight, posted after that night's settlement ran
        self.world.capture("devshop-main", "mer-devshop", 1000, f"{DAY}T23:59:58Z")
        self.world.capture("devshop-main", "mer-devshop", 2000, "2027-04-14T09:00:00Z")
        self.world.settle("mer-devshop", "2027-04-14", "2027-04-15T00:15:00Z")
        row = self.rows(settlement_report.build("2027-04-14", self.view()))["devshop-main"]
        self.assertEqual(row["status"], "settled")
        self.assertEqual(row["net"], 985 + 1970)
        self.assertEqual((row["type:capture"], row["carried"]), (985 + 1970, 0))
        late = [e for e in settlement_report.build("2027-04-14", self.view())["entries"] if e["posted_at"] < "2027-04-14" and e["account"] == "devshop-main"]
        self.assertEqual([e["amount"] for e in late], [985])

    def test_the_transactions_nets_must_be_its_entries(self):
        txn = self.world.settle("mer-devshop", DAY, "2027-04-14T00:15:00Z")
        self.world.dynamodb.put(settings.TRANSACTIONS_TABLE, dict(txn, nets=[{"currency": "USD", "net": 1}]))
        report = settlement_report.build(DAY, self.view(), "mer-devshop")
        self.assertEqual(report["problems"][0]["settlement_ref"], txn["txn_ref"])
        self.assertFalse(settlement_report.clean(report))

    def test_one_merchant(self):
        report = settlement_report.build(BEFORE, self.view(), "mer-devmarket")
        self.assertEqual(sorted(self.rows(report)), ["devmarket-eu", "devmarket-main"])

    def test_the_entries_of_each_net_carry_no_payer(self):
        report = settlement_report.build(BEFORE, self.view())
        self.assertEqual(len(report["entries"]), 4)
        self.assertEqual(sum(e["amount"] for e in report["entries"] if e["account"] == "devshop-main"), 6155)
        for entry in report["entries"]:
            self.assertFalse([name for name in entry if name.startswith("payer")])
        self.assertNotIn("pyr_example", str(report))


class MerchantBalancesTest(Base):
    def test_balances_at_the_end_of_each_day(self):
        before = self.rows(merchant_balances.build(BEFORE, self.view()))
        after = self.rows(merchant_balances.build(DAY, self.view()))
        self.assertEqual((before["devshop-main"]["pending"], before["devshop-main"]["payable"]), (6155, 0))
        self.assertEqual((after["devshop-main"]["pending"], after["devshop-main"]["payable"],
                          after["devshop-main"]["paidout"]), (8668, 155, 6000))
        self.assertEqual(after["devshop-main"]["clearing"], -(1250 + 4999 + 8800))

    def test_the_report_is_the_entries_not_the_balance_rows(self):
        self.world.balance("devshop-main.pending", 1)
        row = self.rows(merchant_balances.build(DAY, self.view()))["devshop-main"]
        self.assertEqual(row["pending"], 8668)

    def test_one_column_per_role(self):
        report = merchant_balances.build(DAY, self.view())
        self.assertEqual(report_files.table("merchant_balances", report["rows"])[0],
                         ["merchant", "merchant_account", "currency"] + list(accounts.roles().values()))
        self.assertEqual(list(accounts.roles().values())[:5], ["pending", "payable", "fees", "clearing", "paidout"])
        roles = dict(accounts.roles(), merchant_reserve="reserve")
        with mock.patch.object(accounts, "roles", return_value=roles):
            report = merchant_balances.build(DAY, self.view())
            self.assertEqual(report_files.table("merchant_balances", report["rows"])[0][-1], "reserve")
        self.assertEqual(self.rows(report)["devshop-main"]["reserve"], 0)

    def test_movement_of_the_day(self):
        detail = {d["account"]: d for d in merchant_balances.build(DAY, self.view())["detail"]}
        pending = detail["devshop-main"]["roles"]["pending"]
        self.assertEqual(pending, {"opening": 6155, "credit": 8668, "debit": 6155, "closing": 8668})

    def test_totals_per_currency(self):
        report = merchant_balances.build(DAY, self.view())
        self.assertEqual([t["currency"] for t in report["totals"]], ["USD"])
        self.assertEqual(report["totals"][0]["paidout"], 6000)

    def test_platform_accounts_have_their_own_rows(self):
        self.world.dynamodb.put(settings.BALANCES_TABLE, {"account_id": "platform.example", "balance": 0, "next_seq": 2,
                                                          "merchant_id": "platform", "account": "platform", "role": "example"})
        self.world.entry("platform.example", "pfx_1", "maintenance", "debit", 500, f"{DAY}T08:00:00Z")
        report = merchant_balances.build(DAY, self.view())
        self.assertEqual([r["account"] for r in report["rows"]].count("platform"), 0)
        self.assertEqual(report["platform"], [{"ledger_account": "platform.example", "currency": "USD", "opening": 0,
                                               "credit": 0, "debit": 500, "closing": -500}])
        self.assertEqual(merchant_balances.build(DAY, self.view(), "mer-devshop")["platform"], [])


if __name__ == "__main__":
    unittest.main()
