"""`ledgerctl finance` (bin/ledgerctl.d/finance.py), run in this process against the fakes, with
ll-finance-reports in the fake Lambda."""

import contextlib
import datetime as dt
import importlib.machinery
import importlib.util
import io
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

import finance_fakes  # noqa: E402
from common import timeutil  # noqa: E402

REPO = finance_fakes.REPO


def ledgerctl():
    loader = importlib.machinery.SourceFileLoader("ledgerctl_finance_under_test", str(REPO / "bin" / "ledgerctl"))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


class FinancePluginTest(unittest.TestCase):
    def setUp(self):
        self.world = finance_fakes.FinanceWorld()
        self.addCleanup(self.world.uninstall)
        finance_fakes.dev_day(self.world, "2027-04-13")
        self.cli = ledgerctl()
        for target, value in ((timeutil, dt.date(2027, 5, 3)),):
            patch = mock.patch.object(target, "utc_today", return_value=value)
            patch.start()
            self.addCleanup(patch.stop)

    def run_cli(self, *argv) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            status = self.cli.main(list(argv))
        return status, out.getvalue(), err.getvalue()

    def test_help_lists_the_finance_commands(self):
        with self.assertRaises(SystemExit):
            self.run_cli("finance", "--help")

    def test_trial_balance_table(self):
        status, out, _ = self.run_cli("finance", "trial-balance", "--date", "2027-04-13", "--by-type")
        self.assertEqual(status, 0)
        self.assertIn("trial balance 2027-04-13 (the day's movements): balanced, 6 transactions, 15 lines", out)
        self.assertIn("processor receivable", out)
        self.assertIn("USD: debit 575.49, credit 575.49, difference 0.00", out)
        self.assertIn("settlement", out.split("by transaction type:")[1])

    def test_trial_balance_json(self):
        status, out, _ = self.run_cli("finance", "trial-balance", "--date", "2027-04-13", "--json")
        self.assertEqual((status, json.loads(out)["status"]), (0, "balanced"))

    def test_a_refused_trial_balance_says_why(self):
        self.world.adjust("devshop-main", "mer-devshop", "goodwill_credit", 300, "2027-04-13T20:00:00Z")
        status, _, err = self.run_cli("finance", "trial-balance", "--date", "2027-04-13")
        self.assertEqual(status, 1)
        self.assertIn("unmapped_types: 2027-04-13 has transaction types without a GL mapping: goodwill_credit (1)", err)

    def test_balances(self):
        status, out, _ = self.run_cli("finance", "balances", "--date", "2027-04-13", "--merchant", "mer-devshop")
        self.assertEqual(status, 0)
        from common import accounts
        lines = out.splitlines()
        suffixes = list(accounts.roles().values())
        self.assertEqual(lines[1].split(), ["merchant", "merchant_account", "currency"] + suffixes)
        row = dict(zip(suffixes, lines[2].split()[3:]))
        self.assertEqual(lines[2].split()[:3], ["mer-devshop", "devshop-main", "USD"])
        self.assertEqual([row[name] for name in ("pending", "payable", "fees", "clearing", "paidout")],
                         ["86.68", "1.55", "2.26", "-150.49", "60.00"])

    def test_settlement_exit_status_says_whether_finance_must_look(self):
        status, out, _ = self.run_cli("finance", "settlement", "--date", "2027-04-12", "--entries")
        self.assertEqual(status, 0)
        import settlement_report
        self.assertIn(f"settled types (ll-settlement-compute): {', '.join(settlement_report.settled_types())}", out)
        self.assertIn("entries:", out)
        status, out, _ = self.run_cli("finance", "settlement", "--date", "2027-04-13")
        self.assertEqual(status, 1)
        self.assertIn("due", out)

    def test_gl_compare(self):
        status, out, _ = self.run_cli("finance", "gl-compare", "--date", "2027-04-13")
        self.assertEqual((status, out.strip()), (0, "2027-04-13: ledger 15 lines, GL journal 15 lines: agree"))
        self.world.capture("devshop-main", "mer-devshop", 3000, "2027-04-13T17:00:00Z", book=False)
        status, out, _ = self.run_cli("finance", "gl-compare", "--date", "2027-04-13")
        self.assertEqual(status, 1)
        self.assertEqual(out.count("missing_in_gl"), 3)

    def test_run_and_reports(self):
        status, out, _ = self.run_cli("finance", "run", "--date", "2027-04-12")
        self.assertEqual(status, 0)
        self.assertEqual(json.loads(out)["failed"], [])
        status, out, _ = self.run_cli("finance", "reports", "--date", "2027-04-12")
        self.assertIn("reports/2027-04-12/trial-balance.csv", out.splitlines())
        status, out, _ = self.run_cli("finance", "reports", "--date", "2027-04-20")
        self.assertEqual(out.strip(), "no reports kept for 2027-04-20")

    def test_close_reopen_and_check(self):
        self.world.settle("mer-devshop", "2027-04-13", "2027-04-14T00:15:00Z")
        self.world.settle("mer-devmarket", "2027-04-13", "2027-04-14T00:15:01Z")
        status, _, err = self.run_cli("finance", "close", "2027-04", "--as", "risk")
        self.assertEqual(status, 1)
        self.assertIn("forbidden", err)
        status, out, _ = self.run_cli("finance", "close", "2027-04", "--as", "finance-ops")
        self.assertEqual((status, json.loads(out)["period"]["status"]), (0, "closed"))
        status, out, _ = self.run_cli("finance", "periods")
        self.assertIn("2027-04  closed", out)
        status, out, _ = self.run_cli("finance", "check-period", "2027-04")
        self.assertEqual(status, 0)
        self.assertIn("unchanged", out)
        status, out, _ = self.run_cli("finance", "reports", "--period", "2027-04")
        self.assertIn("reports/close/2027-04/trial-balance.csv", out)
        status, out, _ = self.run_cli("finance", "reopen", "2027-04", "--as", "finance-ops", "--reason", "a late correction")
        self.assertEqual((status, json.loads(out)["period"]["status"]), (0, "reopened"))
        status, _, err = self.run_cli("finance", "check-period", "2027-04")
        self.assertEqual(status, 1)
        self.assertIn("not_closed", err)

    def test_a_failed_close_lists_the_problems(self):
        status, _, err = self.run_cli("finance", "close", "2027-04", "--as", "finance-ops")
        self.assertEqual(status, 1)
        self.assertIn("checks_failed", err)
        self.assertIn('"check": "settlement"', err)


if __name__ == "__main__":
    unittest.main()
