"""The payout plugins of bin/ledgerctl (payout-returns, payout-recon, payout-schedule, payout-bank), run in
this process against the fakes, with ll-payouts and ll-payout-returns running in the fake Lambda."""

import contextlib
import datetime as dt
import importlib.machinery
import importlib.util
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

import payout_fakes  # noqa: E402
from common import timeutil  # noqa: E402

REPO = payout_fakes.REPO
MONDAY = dt.date(2027, 4, 19)


def ledgerctl():
    loader = importlib.machinery.SourceFileLoader("ledgerctl_payouts_under_test", str(REPO / "bin" / "ledgerctl"))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


class PluginsTest(unittest.TestCase):
    def setUp(self):
        self.world = payout_fakes.World()
        self.addCleanup(self.world.uninstall)
        self.world.merchant("mer-example", accounts=["example-main"])
        self.world.merchant("mer-devshop", accounts=["devshop-main"], schedule="daily", rail="platform_wallet")
        self.world.balance("example-main.payable", 50000)
        self.world.balance("devshop-main.payable", 7000)
        self.cli = ledgerctl()
        patch = mock.patch.object(timeutil, "utc_today", return_value=MONDAY)
        patch.start()
        self.addCleanup(patch.stop)

    def run_cli(self, *argv) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            status = self.cli.main(list(argv))
        return status, out.getvalue(), err.getvalue()

    def payout_run(self) -> dict:
        answer = self.world.lambda_.invoke(FunctionName="ll-payouts", Payload=json.dumps({"schedule": "weekly"}).encode())
        return json.loads(answer["Payload"].read())

    def post_payouts(self, run: dict) -> None:
        """What ll-poster would do with the run's requests: the payout transactions and entries."""
        for item in run["paid"]:
            self.world.payout(item["account_id"], item["merchant_id"], item["amount"], posted_at="2027-04-19T06:01:00Z",
                              rail=item["rail"], run_id=run["run_id"], txn_ref=item["txn_ref"])

    def test_help_lists_the_payout_commands(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.assertRaises(SystemExit):
            self.cli.main(["--help"])
        for command in ("payout-returns", "payout-recon", "payout-schedule", "payout-bank"):
            self.assertIn(command, out.getvalue())

    def test_from_payment_file_to_acknowledgement_to_return_to_sending_again(self):
        run = self.payout_run()
        self.post_payouts(run)
        refs = {item["account_id"]: item["txn_ref"] for item in run["paid"]}
        status, out, _ = self.run_cli("payout-bank", "simulate", "ack", run["run_id"], "--reject", f"{refs['devshop-main']}:WALLET_RETRY",
                                      "--received-at", "2027-04-19T09:30:00Z")
        self.assertEqual(status, 0, out)
        for key in ("bank/acks/2027-04-19.txt", "wallet/acks/2027-04-19.xml"):
            status, out, _ = self.run_cli("payout-bank", "reprocess", key)
            self.assertEqual(status, 0, out)
        status, out, _ = self.run_cli("payout-recon", "run", run["run_id"], "--json")
        says = {line["ref"]: line["rail_says"] for line in json.loads(out)["lines"]}
        self.assertEqual(says, {refs["example-main"]: "accepted", refs["devshop-main"]: "rejected"})
        status, out, _ = self.run_cli("payout-recon", "list", "--exceptions", "--run", run["run_id"], "--json")
        self.assertEqual([row["ref"] for row in json.loads(out)], [refs["devshop-main"]])

        status, out, _ = self.run_cli("payout-bank", "simulate", "return", refs["example-main"], "--reason", "AC04",
                                      "--on", "2027-04-21")
        self.assertEqual(status, 0)
        key = out.split("s3://ll-bank-inbound/")[1].strip()
        self.run_cli("payout-bank", "reprocess", key)
        status, out, _ = self.run_cli("payout-returns", "list", "--open", "--json")
        rows = {row["return_id"]: row for row in json.loads(out)}
        self.assertEqual({k: v["status"] for k, v in rows.items()},
                         {refs["example-main"]: "waiting", refs["devshop-main"]: "ready"})
        self.assertEqual(rows[refs["example-main"]]["shown_amount"], "500.00 USD")

        status, _, err = self.run_cli("payout-returns", "ready", refs["example-main"], "--as", "risk", "--reason", "x")
        self.assertEqual(status, 1)
        self.assertIn("forbidden", err)
        status, out, _ = self.run_cli("payout-returns", "ready", refs["example-main"], "--as", "finance-ops",
                                      "--reason", "New account confirmed by the merchant in writing.")
        self.assertEqual(status, 0, out)

        status, out, _ = self.run_cli("payout-returns", "show", refs["example-main"], "--json")
        shown = json.loads(out)
        self.assertEqual([h["action"] for h in shown["return"]["history"]], ["recorded", "ready"])
        self.assertEqual(len(shown["payout_entries"]), 2)

        second = self.payout_run()
        self.assertEqual(sorted(item["return_id"] for item in second["resent"]), sorted(refs.values()))

    def test_bank_files_and_check(self):
        run = self.payout_run()
        self.post_payouts(run)
        self.run_cli("payout-bank", "simulate", "ack", run["run_id"], "--received-at", "2027-04-19T09:30:00Z")
        self.run_cli("payout-bank", "reprocess", "bank/acks/2027-04-19.txt")
        status, out, _ = self.run_cli("payout-bank", "files", "--json")
        self.assertEqual([row["key"] for row in json.loads(out)], ["bank/acks/2027-04-19.txt"])
        status, out, _ = self.run_cli("payout-bank", "show", "bank/acks/2027-04-19.txt", "--json")
        self.assertEqual(json.loads(out)["acknowledgement"]["counts"], {"accepted": 1})
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "bank.txt"
            path.write_text(self.world.s3.text("ll-payout-files", "runs/2027-04-19/bank.txt"))
            status, out, _ = self.run_cli("payout-bank", "check", str(path))
            self.assertEqual(status, 0, out)
            self.assertIn("1 line(s)", out)
            path.write_text("HA garbage\n")
            status, out, _ = self.run_cli("payout-bank", "check", str(path), "--key", "bank/acks/x.txt")
            self.assertEqual(status, 1)
            self.assertIn("NOT usable", out)

    def test_schedule_preview_and_check(self):
        self.world.hold("hld_test3", "mer-devshop")
        status, out, _ = self.run_cli("payout-schedule", "preview", "--date", "2027-04-19", "--json")
        result = json.loads(out)
        self.assertEqual(result["run_id"], "2027-04-19")
        outcomes = {row["merchant_id"]: row["outcome"] for row in result["merchants"]}
        self.assertEqual(outcomes, {"mer-example": "paid", "mer-devshop": "held"})
        status, out, _ = self.run_cli("payout-schedule", "preview", "--date", "2027-04-20", "--json")
        self.assertEqual({r["merchant_id"]: r["outcome"] for r in json.loads(out)["merchants"]},
                         {"mer-example": "not_due", "mer-devshop": "held"})
        self.world.merchant("mer-devmarket", accounts=["devmarket-main"], schedule="fortnightly")
        status, out, _ = self.run_cli("payout-schedule", "check", "--json")
        self.assertEqual(status, 0)
        self.assertEqual(json.loads(out)["terms"][0]["merchant_id"], "mer-devmarket")

    def test_catch_up(self):
        status, out, _ = self.run_cli("payout-schedule", "catch-up", "--date", "2027-04-19", "--json")
        self.assertEqual(status, 0, out)
        self.assertEqual(json.loads(out)["run_id"], "2027-04-19")
        status, _, err = self.run_cli("payout-schedule", "catch-up", "--date", "2027-04-24")
        self.assertEqual(status, 1)


if __name__ == "__main__":
    unittest.main()
