"""bin/ledgerctl with its plugins (bin/ledgerctl.d/), run in this process against the fakes."""

import contextlib
import importlib.machinery
import importlib.util
import io
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

import console_fakes  # noqa: E402
from common import console_client, settings  # noqa: E402

REPO = console_fakes.REPO
PLUGINS = REPO / "bin" / "ledgerctl.d"
REASON = "Contract terminated by the merchant, final payout made"


def ledgerctl():
    loader = importlib.machinery.SourceFileLoader("ledgerctl_under_test", str(REPO / "bin" / "ledgerctl"))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


class LoaderTest(unittest.TestCase):
    def test_every_plugin_is_listed_in_help(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.assertRaises(SystemExit):
            ledgerctl().main(["--help"])
        for command in ("lifecycle", "accounts", "kyc", "terms-history", "frozen", "holds-report", "fee-preview"):
            self.assertIn(command, out.getvalue())

    def test_plugins_define_register(self):
        spec = importlib.util.spec_from_file_location("ledgerctl_plugins", PLUGINS / "__init__.py")
        package = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(package)
        names = [path.stem for path in package.plugins()]
        self.assertEqual(names, sorted(names))
        self.assertNotIn("__init__", names)
        for path in package.plugins():
            self.assertTrue(callable(package.load(path).register), path.name)

    def test_teams_are_checked(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err), self.assertRaises(SystemExit):
            ledgerctl().main(["lifecycle", "suspend", "mer-example", "--reason", REASON, "--as", "marketing"])


class CommandsTest(unittest.TestCase):
    def setUp(self):
        self.world = console_fakes.World()
        self.world.merchant("mer-example", accounts=["example-main"], channel="sales")
        self.world.terms("mer-example", fee_bps=120, fee_cap=2000)
        self.patch = mock.patch.object(console_client, "call", side_effect=lambda method, path, body=None, *, operator:
                                       self.world.api(method, path, body, operator=operator))
        self.patch.start()
        self.cli = ledgerctl()

    def tearDown(self):
        self.patch.stop()
        self.world.uninstall()

    def run_cli(self, *argv) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            status = self.cli.main(list(argv))
        return status, out.getvalue(), err.getvalue()

    def test_suspend_show_reinstate(self):
        status, out, _ = self.run_cli("lifecycle", "suspend", "mer-example", "--reason", REASON, "--case", "RSK-12",
                                      "--as", "risk")
        self.assertEqual(status, 0)
        self.assertEqual(json.loads(out)["status"], "suspended")
        status, out, _ = self.run_cli("lifecycle", "show", "mer-example", "--json")
        shown = json.loads(out)
        self.assertFalse(shown["paid_by_payout_runs"])
        self.assertEqual([step["change"] for step in shown["timeline"]], ["onboarded", "suspend"])
        status, _, err = self.run_cli("lifecycle", "reinstate", "mer-example", "--reason", REASON, "--as", "finance-ops")
        self.assertEqual(status, 1)
        self.assertIn("403 forbidden", err)

    def test_closing_reads_the_balances_first(self):
        self.world.balance("example-main.payable", 3000)
        status, out, _ = self.run_cli("lifecycle", "check-close", "mer-example", "--json")
        self.assertEqual(status, 1)
        self.assertEqual(json.loads(out)["outstanding"], {"example-main.payable": 3000})
        status, _, err = self.run_cli("lifecycle", "close", "mer-example", "--reason", REASON, "--as", "finance-ops")
        self.assertEqual(status, 1)
        self.assertIn("money_outstanding", err)
        self.world.balance("example-main.payable", 0)
        status, out, _ = self.run_cli("lifecycle", "close", "mer-example", "--reason", REASON, "--as", "finance-ops")
        self.assertEqual((status, json.loads(out)["status"]), (0, "closed"))

    def test_accounts_open_and_list(self):
        status, out, _ = self.run_cli("accounts", "open", "--merchant", "mer-example", "--account", "example-eu",
                                      "--timezone", "Europe/Berlin", "--as", "sales-ops")
        self.assertEqual(status, 0, out)
        status, out, _ = self.run_cli("accounts", "list", "mer-example", "--json")
        rows = {row["account_id"]: row for row in json.loads(out)}
        self.assertEqual((rows["example-eu"]["timezone"], rows["example-eu"]["timezone_source"]), ("Europe/Berlin", "account"))
        self.assertEqual((rows["example-main"]["timezone"], rows["example-main"]["timezone_source"]), ("Europe/London", "merchant"))

    def test_kyc_by_command(self):
        self.run_cli("kyc", "request", "mer-example", "--as", "onboarding")
        status, _, _ = self.run_cli("kyc", "submitted", "mer-example", "--document", "company_registration:2028-02-20",
                                    "--document", "director_identity:2028-02-20:2029-01-31",
                                    "--document", "bank_account:2028-02-21", "--as", "onboarding")
        self.assertEqual(status, 0)
        self.run_cli("kyc", "review", "mer-example", "--as", "risk")
        status, out, _ = self.run_cli("kyc", "verify", "mer-example", "--as", "risk")
        self.assertEqual(json.loads(out)["state"], "verified")
        status, out, _ = self.run_cli("kyc", "due", "--within", "3650", "--json")
        self.assertEqual([row["merchant_id"] for row in json.loads(out)], ["mer-example"])

    def test_frozen_and_holds_report(self):
        self.world.hold("hold_a1", "mer-example", placed_by="risk")
        self.world.balance("example-main.payable", 4100)
        status, out, _ = self.run_cli("frozen")
        self.assertIn("mer-example", out)
        self.assertIn("example-main.payable 4100", out)
        status, out, _ = self.run_cli("holds-report", "--since", "2028-01-01", "--until", "2028-01-31",
                                      "--as-of", "2028-03-02", "--json")
        self.assertEqual(json.loads(out)["by_team"]["risk"]["active"], 1)

    def test_terms_history_through_the_console(self):
        self.world.audit("terms:mer-example", "terms.create", "2027-06-02T11:20:00Z", version=1)
        status, out, _ = self.run_cli("terms-history", "mer-example", "--json")
        fields = {line["field"]: line for line in json.loads(out)["fields"]}
        self.assertEqual(fields["fee_bps"]["state"], "contracted")
        self.assertEqual(fields["fee_bps"]["set_in"]["version"], 1)
        self.assertEqual(json.loads(out)["problems"], [])
        status, out, _ = self.run_cli("terms-history", "mer-example", "--check")
        self.assertEqual(status, 0)

    def test_fee_preview(self):
        status, out, _ = self.run_cli("fee-preview", "--merchant", "mer-example", "--amount", "12.50", "--account",
                                      "example-main", "--json")
        capture = json.loads(out)["captures"][0]
        self.assertEqual((capture["gross"], capture["fee"], capture["fee_display"]), (1250, 15, "0.15"))
        status, out, _ = self.run_cli("fee-preview", "--merchant", "mer-example", "--minor", "500000", "--set", "fee_cap=null",
                                      "--json")
        row = json.loads(out)["amounts"][0]
        self.assertEqual((row["fee_now"], row["fee_proposed"]), (2000, 6000))
        status, out, _ = self.run_cli("fee-preview", "--merchant", "mer-example", "--minor", "1000")
        self.assertIn("example", out)
        with self.assertRaises(SystemExit):
            self.run_cli("fee-preview", "--merchant", "mer-example", "--set", "dispute_fee=0")


if __name__ == "__main__":
    unittest.main()
