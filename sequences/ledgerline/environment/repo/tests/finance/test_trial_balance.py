"""The daily trial balance and the comparison with the GL journal, on a development day in the fakes."""

import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

import finance_fakes  # noqa: E402
import gl_compare  # noqa: E402
import ledger_view  # noqa: E402
import trial_balance  # noqa: E402
from common import journal, posting_rules, settings  # noqa: E402

DAY = "2027-04-13"


class Base(unittest.TestCase):
    def setUp(self):
        self.world = finance_fakes.FinanceWorld()
        self.addCleanup(self.world.uninstall)
        self.made = finance_fakes.dev_day(self.world, DAY)

    def view(self):
        return ledger_view.LedgerView()


class TrialBalanceTest(Base):
    def test_a_development_day_balances(self):
        report = trial_balance.build(DAY, self.view())
        self.assertEqual(report["status"], "balanced")
        self.assertEqual(report["out_of_balance"], {})
        self.assertEqual(report["transactions"], 6)
        total = report["totals"][0]
        self.assertEqual((total["currency"], total["difference"]), ("USD", 0))
        self.assertEqual(report["warnings"], [])

    def test_it_reproduces_the_gl_exports_totals(self):
        report = trial_balance.build(DAY, self.view())
        exported = journal.totals_by_account(self.world.gl_lines(DAY))
        mine = {(row["gl_account"], row["currency"]): {"debit": row["debit"], "credit": row["credit"],
                                                       "lines": row["lines"]} for row in report["rows"]}
        self.assertEqual(mine, exported)

    def test_rows_by_account_and_by_type(self):
        report = trial_balance.build(DAY, self.view())
        rows = {row["gl_account"]: row for row in report["rows"]}
        self.assertEqual(rows["1010"]["credit"], 6000)
        self.assertEqual(rows["1010"]["gl_name"], "bank")
        self.assertEqual(rows["2200"]["net"], 6000 - rows["2200"]["credit"])
        types = {row["txn_type"]: row for row in report["by_type"]}
        self.assertEqual(sorted(types), ["capture", "payout", "settlement"])
        self.assertEqual(types["capture"]["transactions"], 3)
        self.assertEqual(types["settlement"]["transactions"], 2)

    def test_a_day_without_transactions_balances_empty(self):
        report = trial_balance.build("2027-04-20", self.view())
        self.assertEqual((report["status"], report["rows"], report["transactions"]), ("balanced", [], 0))

    def test_a_posting_rule_without_a_mapping_refuses_every_day(self):
        rules = dict(posting_rules.rules(), goodwill_credit={
            "legs": [{"role": "platform_fees", "side": "debit", "amount": "amount"},
                     {"role": "merchant_pending", "side": "credit", "amount": "amount"}]})
        with mock.patch.object(posting_rules, "rules", return_value=rules):
            with self.assertRaises(trial_balance.Refused) as caught:
                trial_balance.build("2027-04-20", self.view())
        self.assertEqual(caught.exception.code, "mapping_incomplete")
        self.assertIn("goodwill_credit", caught.exception.detail)

    def test_a_day_with_an_unmapped_type_is_refused(self):
        self.world.adjust("devshop-main", "mer-devshop", "goodwill_credit", 300, f"{DAY}T15:00:00Z")
        with self.assertRaises(trial_balance.Refused) as caught:
            trial_balance.build(DAY, self.view())
        self.assertEqual(caught.exception.code, "unmapped_types")
        self.assertEqual(caught.exception.problems, [{"txn_type": "goodwill_credit", "transactions": 1}])

    def test_a_transaction_it_cannot_read_is_refused(self):
        self.world.dynamodb.put(settings.TRANSACTIONS_TABLE, {
            "txn_ref": "cap_unreadable", "txn_type": "capture", "merchant_id": "mer-devshop",
            "account_id": "devshop-main", "amount": 100, "posted_at": f"{DAY}T16:00:00Z", "status": "posted"})
        with self.assertRaises(trial_balance.Refused) as caught:
            trial_balance.build(DAY, self.view())
        self.assertEqual(caught.exception.code, "unreadable_transactions")
        self.assertEqual(caught.exception.problems[0]["txn_ref"], "cap_unreadable")

    def test_an_unnamed_gl_account_is_a_warning(self):
        maps = dict(journal.mapping(), payout=[{"gl": "2200", "side": "debit", "amount": "amount"},
                                               {"gl": "1020", "side": "credit", "amount": "amount"}])
        with mock.patch.object(journal, "mapping", return_value=maps):
            report = trial_balance.build(DAY, self.view())
        self.assertEqual(report["warnings"], ["GL account 1020 has no name in contracts/report_columns.yaml"])

    def test_a_period_is_the_sum_of_its_days(self):
        view = self.view()
        days = [trial_balance.build(day, view) for day in ("2027-04-12", DAY)]
        month = trial_balance.combine("2027-04", days)
        self.assertEqual(month["status"], "balanced")
        self.assertEqual(month["transactions"], 10)
        rows = {row["gl_account"]: row for row in month["rows"]}
        self.assertEqual(rows["1210"]["debit"], sum(r["debit"] for d in days for r in d["rows"] if r["gl_account"] == "1210"))


class GlCompareTest(Base):
    def test_the_ledger_and_the_gl_journal_agree(self):
        report = gl_compare.build(DAY, self.view())
        self.assertTrue(report["agrees"])
        self.assertEqual(report["ledger_lines"], report["gl_lines"])
        self.assertTrue(all(row["agrees"] for row in report["totals"]))

    def test_an_event_the_gl_export_never_received(self):
        txn = self.world.capture("devshop-main", "mer-devshop", 3000, f"{DAY}T17:00:00Z", book=False)
        report = gl_compare.build(DAY, self.view())
        self.assertFalse(report["agrees"])
        self.assertEqual(report["counts"]["missing_in_gl"], 3)
        self.assertEqual({row["txn_ref"] for row in report["differences"]}, {txn["txn_ref"]})

    def test_a_line_the_gl_export_booked_otherwise(self):
        line = self.world.gl_lines(DAY)[0]
        self.world.dynamodb.put(settings.GL_JOURNAL_TABLE, dict(line, amount=int(line["amount"]) + 1))
        report = gl_compare.build(DAY, self.view())
        self.assertEqual(report["counts"]["differs"], 1)
        self.assertEqual(report["differences"][0]["line_id"], line["line_id"])

    def test_a_line_no_transaction_of_the_day_books(self):
        self.world.dynamodb.put(settings.GL_JOURNAL_TABLE, {
            "day": DAY, "line_id": "cap_elsewhere:USD:1", "txn_ref": "cap_elsewhere", "txn_type": "capture",
            "account": "devshop-main", "gl_account": "1210", "side": "debit", "amount": 10, "currency": "USD"})
        report = gl_compare.build(DAY, self.view())
        self.assertEqual(report["counts"]["missing_in_ledger"], 1)

    def test_a_day_the_gl_export_could_not_book(self):
        txn = self.world.adjust("devshop-main", "mer-devshop", "goodwill_credit", 300, f"{DAY}T15:00:00Z")
        self.world.book("EntryPosted", {"txn_ref": txn["txn_ref"], "txn_type": "goodwill_credit", "merchant_id": "mer-devshop",
                                        "account_id": "devshop-main", "amount": 300, "fee": 0, "posted_at": txn["posted_at"]})
        report = gl_compare.build(DAY, self.view())
        self.assertTrue(report["agrees"])            # both journals hold the same unmapped line ...
        self.assertEqual(report["unmapped"], {"goodwill_credit": 1})   # ... which the comparison names
        self.world.dynamodb.tables[settings.GL_JOURNAL_TABLE].pop((DAY, f"{txn['txn_ref']}:unmapped"))
        self.world.dynamodb.put(settings.GL_JOURNAL_TABLE, {
            "day": DAY, "line_id": f"{txn['txn_ref']}:unmapped", "unmapped": True, "txn_ref": txn["txn_ref"],
            "txn_type": "goodwill_credit", "account": "devshop-main", "currency": "USD"})
        self.assertTrue(gl_compare.build(DAY, self.view())["agrees"])

    def test_a_line_the_gl_export_left_unmapped(self):
        txn = self.made["captures"][-1]
        for line in [l for l in self.world.gl_lines(DAY) if l["txn_ref"] == txn["txn_ref"]]:
            self.world.dynamodb.tables[settings.GL_JOURNAL_TABLE].pop((DAY, line["line_id"]))
        self.world.dynamodb.put(settings.GL_JOURNAL_TABLE, {
            "day": DAY, "line_id": f"{txn['txn_ref']}:unmapped", "unmapped": True, "txn_ref": txn["txn_ref"],
            "txn_type": "capture", "account": "devmarket-main", "currency": "USD"})
        report = gl_compare.build(DAY, self.view())
        self.assertEqual(report["counts"]["unmapped_in_gl"], 1)
        self.assertEqual(report["counts"]["missing_in_gl"], 3)


if __name__ == "__main__":
    unittest.main()
