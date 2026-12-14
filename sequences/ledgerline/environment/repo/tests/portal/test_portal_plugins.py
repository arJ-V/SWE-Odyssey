"""The webhooks and portal plugins of bin/ledgerctl, run in this process against the fakes: ll-webhooks
runs in the fake Lambda, MerchantAPI is answered by ll-portal's entry point."""

from __future__ import annotations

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

import portal_fakes  # noqa: E402
import webhook_samples  # noqa: E402
from common import api_client  # noqa: E402

REPO = portal_fakes.REPO
M, A = "mer-example", "example-main"


def ledgerctl():
    loader = importlib.machinery.SourceFileLoader("ledgerctl_portal_under_test", str(REPO / "bin" / "ledgerctl"))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


class PluginCase(unittest.TestCase):
    def setUp(self):
        self.world = portal_fakes.World()
        self.addCleanup(self.world.uninstall)
        self.world.merchant(M, accounts=[A])
        self.world.merchant("mer-devshop", accounts=["devshop-main"])
        self.cli = ledgerctl()
        patch = mock.patch.object(api_client, "call", self.world.api_call)
        patch.start()
        self.addCleanup(patch.stop)

    def run_cli(self, *argv) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            status = self.cli.main(list(argv))
        return status, out.getvalue(), err.getvalue()


class WebhooksPluginTest(PluginCase):

    def test_register_list_show_without_secrets(self):
        status, out, err = self.run_cli("webhooks", "register", "--merchant", M, "--url", "https://hooks.example.com/x",
                                        "--topics", "payout.sent,settlement.completed", "--as", "support")
        self.assertEqual(status, 0, err)
        registered = json.loads(out)
        endpoint_id, secret = registered["endpoint"]["endpoint_id"], registered["secret"]
        status, out, _ = self.run_cli("webhooks", "endpoints", "--merchant", M)
        self.assertIn(endpoint_id, out)
        self.assertNotIn(secret, out)
        status, out, _ = self.run_cli("webhooks", "show", endpoint_id)
        self.assertNotIn(secret, out)
        self.assertEqual(json.loads(out)["history"][0]["action"], "register")

    def test_refusals_exit_1_with_the_functions_code(self):
        status, _, err = self.run_cli("webhooks", "register", "--merchant", M, "--url", "https://hooks.example.com/x",
                                      "--as", "risk")
        self.assertEqual(status, 1)
        self.assertIn("ll-webhooks: not_allowed", err)
        status, _, err = self.run_cli("webhooks", "register", "--merchant", M, "--as", "support")
        self.assertEqual(status, 2)

    def test_deliveries_due_and_redeliver(self):
        out = self.run_cli("webhooks", "register", "--merchant", M, "--url", "https://hooks.example.com/x", "--as", "support")[1]
        endpoint_id = json.loads(out)["endpoint"]["endpoint_id"]
        self.world.endpoints.answer("https://hooks.example.com/x", 500)
        self.world.event("PayoutSent", webhook_samples.payout_sent(M, A))
        status, out, _ = self.run_cli("webhooks", "deliveries", endpoint_id, "--json")
        rows = json.loads(out)
        self.assertEqual([r["state"] for r in rows], ["retrying"])
        self.assertFalse(rows[0]["has_body"] is False)
        self.assertNotIn("body", rows[0])
        self.assertEqual(rows[0]["attempt_log"][0]["status"], 500)
        status, _, err = self.run_cli("webhooks", "redeliver", rows[0]["delivery_id"], "--as", "support")
        self.assertEqual(status, 1)
        self.assertIn("not_failed", err)

    def test_pull_verifies_with_the_client_library_and_acknowledges(self):
        out = self.run_cli("webhooks", "register", "--merchant", M, "--pull", "--as", "onboarding")[1]
        registered = json.loads(out)
        endpoint_id, secret = registered["endpoint"]["endpoint_id"], registered["secret"]
        self.world.event("PayoutSent", webhook_samples.payout_sent(M, A, 4100))
        status, out, err = self.run_cli("webhooks", "pull", endpoint_id, "--secret", "whsec_wrong")
        self.assertEqual(status, 1)
        self.assertEqual(json.loads(out)["deliveries"][0]["reason"], "mismatch")
        status, out, err = self.run_cli("webhooks", "pull", endpoint_id, "--secret", secret, "--ack")
        self.assertEqual(status, 0, err)
        pulled = json.loads(out)
        self.assertEqual(pulled["deliveries"][0]["event"]["data"]["amount"], 4100)
        self.assertEqual(pulled["acknowledged"]["acknowledged"], 1)
        status, out, _ = self.run_cli("webhooks", "pull", endpoint_id, "--secret", secret)
        self.assertEqual(json.loads(out)["deliveries"], [])


class PortalPluginTest(PluginCase):
    def test_accounts_and_lists_as_the_merchant(self):
        for n in range(3):
            self.world.payout(A, M, 1000 + n, posted_at=f"2027-04-0{n + 1}T06:00:00Z", run_id=f"weekly-2027-04-0{n + 1}")
        status, out, _ = self.run_cli("portal", "accounts", "--merchant", M)
        self.assertEqual(status, 0)
        self.assertIn(A, out)
        status, out, _ = self.run_cli("portal", "payouts", "--merchant", M, "--account", A, "--limit", "2", "--json")
        first = json.loads(out)
        self.assertEqual(len(first["payouts"]), 2)
        self.assertTrue(first["next_cursor"])
        status, out, _ = self.run_cli("portal", "payouts", "--merchant", M, "--account", A, "--limit", "2", "--all", "--json")
        self.assertEqual([p["amount"] for p in json.loads(out)["payouts"]], [1002, 1001, 1000])
        status, out, _ = self.run_cli("portal", "payouts", "--merchant", M, "--account", A, "--limit", "2",
                                      "--cursor", first["next_cursor"], "--json")
        self.assertEqual([p["amount"] for p in json.loads(out)["payouts"]], [1000])

    def test_another_merchants_account_is_refused_here_too(self):
        status, _, err = self.run_cli("portal", "payouts", "--merchant", "mer-devshop", "--account", A)
        self.assertEqual(status, 1)
        self.assertIn("403 not_your_account", err)


if __name__ == "__main__":
    unittest.main()
