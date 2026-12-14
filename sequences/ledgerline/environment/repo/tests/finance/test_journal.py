"""common/journal.py: the GL mapping applied to ledger transactions, line for line as ll-gl-export books events."""

import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

import finance_fakes  # noqa: E402
from common import journal, posting_rules  # noqa: E402

DAY = "2027-04-13"


class MappingTest(unittest.TestCase):
    def test_every_rule_that_moves_money_is_mapped(self):
        self.assertEqual(journal.mapping_problems(), [])
        self.assertIn("capture", journal.money_rules())
        self.assertIn("maintenance", journal.amending_rules())
        self.assertNotIn("maintenance", journal.money_rules())

    def test_a_rule_without_a_mapping_is_a_problem(self):
        rules = dict(posting_rules.rules(), goodwill_credit={
            "description": "a test rule", "legs": [{"role": "platform_fees", "side": "debit", "amount": "amount"},
                                                   {"role": "merchant_pending", "side": "credit", "amount": "amount"}]})
        with mock.patch.object(posting_rules, "rules", return_value=rules):
            problems = journal.mapping_problems()
        self.assertEqual(problems, [{"txn_type": "goodwill_credit", "problem": "posting rule without a GL mapping"}])

    def test_a_mapping_that_does_not_balance_is_a_problem(self):
        maps = dict(journal.mapping(), capture=[{"gl": "1210", "side": "debit", "amount": "amount"},
                                                {"gl": "2100", "side": "credit", "amount": "amount - fee"}])
        with mock.patch.object(journal, "mapping", return_value=maps):
            problems = journal.mapping_problems()
        self.assertEqual([p["txn_type"] for p in problems], ["capture"])
        self.assertIn("fee", problems[0]["problem"])

    def test_a_mapping_line_must_name_an_account_and_a_side(self):
        maps = dict(journal.mapping(), payout=[{"gl": "bank", "side": "debit", "amount": "amount"},
                                               {"gl": "1010", "side": "out", "amount": "amount"}])
        with mock.patch.object(journal, "mapping", return_value=maps):
            problems = journal.mapping_problems()
        self.assertEqual(len([p for p in problems if p["txn_type"] == "payout"]), 2)

    def test_accounts_used(self):
        self.assertTrue({"1010", "1210", "2100", "2200", "4010"} <= set(journal.gl_accounts_used()))


class LinesTest(unittest.TestCase):
    def setUp(self):
        self.world = finance_fakes.FinanceWorld()
        self.addCleanup(self.world.uninstall)
        self.world.merchant("mer-example", accounts=["example-main", "example-eu"])

    def test_capture_lines_are_the_gl_exports(self):
        txn = self.world.capture("example-main", "mer-example", 10000, f"{DAY}T10:00:00Z")
        mine = journal.lines_of(txn)
        self.assertEqual([(l["gl_account"], l["side"], l["amount"]) for l in mine],
                         [("1210", "debit", 10000), ("2100", "credit", 9850), ("4010", "credit", 150)])
        theirs = self.world.gl_lines(DAY)
        self.assertEqual(journal.compare(mine, theirs), [])
        self.assertEqual([l["line_id"] for l in mine], [f"{txn['txn_ref']}:USD:{n}" for n in (1, 2, 3)])

    def test_a_capture_without_a_fee_books_no_fee_line(self):
        self.world.merchant("mer-nofee", accounts=["nofee-main"], fee_bps=0)
        txn = self.world.capture("nofee-main", "mer-nofee", 5000, f"{DAY}T10:00:00Z")
        self.assertEqual([l["gl_account"] for l in journal.lines_of(txn)], ["1210", "2100"])

    def test_settlement_books_each_currency_of_its_nets(self):
        self.world.capture("example-main", "mer-example", 10000, "2027-04-12T10:00:00Z")
        self.world.capture("example-eu", "mer-example", 2000, "2027-04-12T11:00:00Z")
        txn = self.world.settle("mer-example", "2027-04-12", f"{DAY}T00:15:00Z")
        lines = journal.lines_of(txn)
        self.assertEqual([(l["gl_account"], l["side"], l["amount"]) for l in lines],
                         [("2100", "debit", 9850 + 1970), ("2200", "credit", 9850 + 1970)])
        self.assertEqual(lines[0]["account"], "mer-example")
        self.assertEqual(journal.compare(lines, self.world.gl_lines(DAY)), [])

    def test_payout_lines(self):
        self.world.capture("example-main", "mer-example", 10000, "2027-04-12T10:00:00Z")
        self.world.settle("mer-example", "2027-04-12", f"{DAY}T00:15:00Z")
        txn = self.world.payout_of("example-main", "mer-example", 9850, f"{DAY}T06:00:00Z")
        self.assertEqual([(l["gl_account"], l["side"]) for l in journal.lines_of(txn)], [("2200", "debit"), ("1010", "credit")])

    def test_a_type_without_a_mapping_books_one_unmapped_line(self):
        txn = self.world.adjust("example-main", "mer-example", "goodwill_credit", 300, f"{DAY}T12:00:00Z")
        lines = journal.lines_of(txn)
        self.assertEqual(len(lines), 1)
        self.assertTrue(lines[0]["unmapped"])
        self.assertEqual(journal.unmapped_types(lines), {"goodwill_credit": 1})

    def test_maintenance_books_nothing(self):
        self.assertEqual(journal.lines_of({"txn_ref": "mnt_1", "txn_type": "maintenance", "merchant_id": "mer-example",
                                           "account_id": "example-main", "posted_at": f"{DAY}T12:00:00Z",
                                           "status": "applied"}), [])

    def test_a_transaction_the_mapping_cannot_read_is_a_problem(self):
        lines, problems = journal.lines_of_all([{"txn_ref": "cap_x", "txn_type": "capture", "merchant_id": "mer-example",
                                                 "account_id": "example-main", "amount": 100,
                                                 "posted_at": f"{DAY}T12:00:00Z", "status": "posted"}])
        self.assertEqual(lines, [])
        self.assertEqual(problems[0]["txn_ref"], "cap_x")
        self.assertIn("fee", problems[0]["problem"])

    def test_the_currency_is_the_transactions_or_its_merchants(self):
        self.world.merchant("mer-other", accounts=["other-main"], currency="EUR")
        self.assertEqual(journal.currency_of({"merchant_id": "mer-other"}), "EUR")
        self.assertEqual(journal.currency_of({"merchant_id": "mer-other", "currency": "USD"}), "USD")
        self.assertEqual(journal.currency_of({"merchant_id": "platform"}), "USD")

    def test_a_day_of_transactions_reads_every_account_and_merchant(self):
        made = finance_fakes.dev_day(self.world, DAY)
        refs = [txn["txn_ref"] for txn in journal.transactions_on(DAY)]
        expected = [t["txn_ref"] for t in made["captures"][4:]] + [t["txn_ref"] for t in made["settlements"]] \
            + [t["txn_ref"] for t in made["payouts"]]
        self.assertEqual(sorted(refs), sorted(expected))
        self.assertEqual(len(journal.transactions_between("2027-04-12", DAY)), len(expected) + 4)


class TotalsTest(unittest.TestCase):
    LINES = [
        {"line_id": "a:USD:1", "txn_ref": "a", "txn_type": "capture", "gl_account": "1210", "side": "debit", "amount": 100, "currency": "USD"},
        {"line_id": "a:USD:2", "txn_ref": "a", "txn_type": "capture", "gl_account": "2100", "side": "credit", "amount": 98, "currency": "USD"},
        {"line_id": "a:USD:3", "txn_ref": "a", "txn_type": "capture", "gl_account": "4010", "side": "credit", "amount": 2, "currency": "USD"},
        {"line_id": "b:EUR:1", "txn_ref": "b", "txn_type": "payout", "gl_account": "2200", "side": "debit", "amount": 50, "currency": "EUR"},
        {"line_id": "b:EUR:2", "txn_ref": "b", "txn_type": "payout", "gl_account": "1010", "side": "credit", "amount": 50, "currency": "EUR"},
        {"line_id": "c:unmapped", "txn_ref": "c", "txn_type": "goodwill_credit", "unmapped": True, "currency": "USD"},
    ]

    def test_totals_never_add_currencies(self):
        totals = journal.totals_by_account(self.LINES)
        self.assertEqual(totals[("1210", "USD")], {"debit": 100, "credit": 0, "lines": 1})
        self.assertEqual(totals[("1010", "EUR")], {"debit": 0, "credit": 50, "lines": 1})
        self.assertEqual(journal.out_of_balance(self.LINES), {})
        by_type = journal.totals_by_type(self.LINES)
        self.assertEqual(by_type[("capture", "USD")], {"transactions": 1, "lines": 3, "debit": 100, "credit": 100})
        self.assertEqual(by_type[("goodwill_credit", "USD")]["transactions"], 1)

    def test_out_of_balance_per_currency(self):
        self.assertEqual(journal.out_of_balance(self.LINES[:2]), {"USD": 2})

    def test_digest_changes_with_any_line(self):
        changed = [dict(line) for line in self.LINES]
        changed[1]["amount"] = 97
        self.assertNotEqual(journal.digest(self.LINES), journal.digest(changed))
        self.assertEqual(journal.digest(self.LINES), journal.digest(list(reversed(self.LINES))))

    def test_compare_names_each_kind_of_difference(self):
        ledger = self.LINES[:5]
        gl = [dict(self.LINES[0], amount=101), self.LINES[1], self.LINES[3], self.LINES[4],
              {"line_id": "z:USD:1", "txn_ref": "z", "txn_type": "capture", "gl_account": "1210", "side": "debit",
               "amount": 5, "currency": "USD"},
              {"line_id": "y:unmapped", "txn_ref": "y", "txn_type": "goodwill_credit", "unmapped": True, "currency": "USD"}]
        problems = {row["line_id"]: row["problem"] for row in journal.compare(ledger, gl)}
        self.assertEqual(problems, {"a:USD:1": "differs", "a:USD:3": "missing_in_gl", "z:USD:1": "missing_in_ledger",
                                    "y:unmapped": "unmapped_in_gl"})

    def test_a_currency_difference_shows_both(self):
        rows = journal.compare([self.LINES[3]], [dict(self.LINES[3], currency="USD")])
        self.assertEqual(rows[0]["currency"], "EUR/USD")


class DaysTest(unittest.TestCase):
    def test_period_days(self):
        self.assertEqual(len(journal.period_days("2027-02")), 28)
        self.assertEqual(journal.period_days("2028-02")[-1], "2028-02-29")
        self.assertEqual(journal.period_days("2027-12")[-1], "2027-12-31")

    def test_previous(self):
        self.assertEqual(journal.previous_period("2027-01"), "2026-12")
        self.assertEqual(journal.previous_period("2027-04"), "2027-03")
        self.assertEqual(journal.previous_day("2027-03-01"), "2027-02-28")

    def test_shown(self):
        self.assertEqual(journal.shown(1250), "12.50")
        self.assertEqual(journal.shown(-5), "-0.05")
        self.assertEqual(journal.shown(None), "")


if __name__ == "__main__":
    unittest.main()
