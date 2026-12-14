"""Webhook endpoints: registration, changes, secrets (services/webhooks/webhook_endpoints.py), through
ll-webhooks' actions as `ledgerctl webhooks` asks for them."""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import portal_fakes  # noqa: E402
import webhook_endpoints  # noqa: E402
import webhook_topics  # noqa: E402

M = "mer-example"


class EndpointCase(unittest.TestCase):
    def setUp(self):
        self.world = portal_fakes.World()
        self.world.merchant(M, accounts=("example-main",))

    def tearDown(self):
        self.world.uninstall()

    def register(self, **extra) -> dict:
        payload = {"action": "register", "operator": "support", "merchant_id": M, "url": "https://hooks.example.com/ll"}
        payload.update(extra)
        ok, answer = self.world.act(**payload)
        self.assertTrue(ok, answer)
        return answer


class RegisterTest(EndpointCase):
    def test_register_answers_the_secret_once_and_keeps_it_in_ssm(self):
        answer = self.register()
        endpoint, secret = answer["endpoint"], answer["secret"]
        self.assertTrue(secret.startswith("whsec_"))
        self.assertEqual(endpoint["secret_hint"], f"whsec_...{secret[-4:]}")
        stored = self.world.ssm.parameters[webhook_endpoints.secret_parameter(endpoint["endpoint_id"])]
        self.assertEqual(stored["Type"], "SecureString")
        self.assertEqual(json.loads(stored["Value"])["current"], secret)
        row = self.world.dynamodb.row("webhook_endpoints", endpoint["endpoint_id"])
        self.assertNotIn(secret, json.dumps(row))
        self.assertEqual(row["status"], "enabled")
        self.assertEqual(row["topics"], webhook_topics.names())
        self.assertEqual(row["history"][0]["action"], "register")

    def test_only_the_contracts_teams_manage_endpoints(self):
        ok, answer = self.world.act(action="register", operator="risk", merchant_id=M, url="https://hooks.example.com/x")
        self.assertFalse(ok)
        self.assertEqual(answer["error"], "not_allowed")
        self.assertEqual(self.world.dynamodb.rows("webhook_endpoints"), [])

    def test_urls_merchants_cannot_have(self):
        for url, code in (("http://hooks.example.com/x", "invalid_url"), ("https://user:pw@hooks.example.com/", "invalid_url"),
                          ("https://10.0.0.8/hook", "invalid_url"), ("https://169.254.169.254/latest", "invalid_url"),
                          ("https://localstack:4566/x", "invalid_url"), ("https://hooks.example.com/#a", "invalid_url"),
                          ("", "invalid_request")):
            ok, answer = self.world.act(action="register", operator="support", merchant_id=M, url=url)
            self.assertFalse(ok, url)
            self.assertEqual(answer["error"], code, url)


    def test_pull_endpoints_have_no_url(self):
        endpoint = self.register(kind="pull", url="")["endpoint"]
        self.assertEqual(endpoint["kind"], "pull")
        self.assertNotIn("url", endpoint)
        ok, answer = self.world.act(action="register", operator="support", merchant_id=M, kind="pull", url="https://x.example.com/")
        self.assertEqual(answer["error"], "invalid_request")


class ChangeTest(EndpointCase):
    def test_disable_enable_keep_a_history(self):
        endpoint_id = self.register()["endpoint"]["endpoint_id"]
        ok, answer = self.world.act(action="disable", operator="onboarding", endpoint_id=endpoint_id, reason="merchant asked")
        self.assertEqual(answer["endpoint"]["status"], "disabled")
        ok, answer = self.world.act(action="disable", operator="support", endpoint_id=endpoint_id, reason="")
        self.assertEqual(answer["error"], "invalid_request")
        ok, answer = self.world.act(action="enable", operator="support", endpoint_id=endpoint_id)
        self.assertEqual(answer["endpoint"]["status"], "enabled")
        row = self.world.dynamodb.row("webhook_endpoints", endpoint_id)
        self.assertEqual([h["action"] for h in row["history"]], ["register", "disable", "enable"])
        self.assertEqual([h["by"] for h in row["history"]], ["support", "onboarding", "support"])
        self.assertEqual(row["record_version"], 3)

    def test_a_change_from_a_stale_read_is_refused(self):
        endpoint_id = self.register()["endpoint"]["endpoint_id"]
        stale = webhook_endpoints.get(endpoint_id)
        webhook_endpoints.disable(endpoint_id, operator="support", reason="first")
        with self.assertRaises(webhook_endpoints.Refused) as refused:
            webhook_endpoints._changed(stale, "update", "support", description="second")
        self.assertEqual(refused.exception.code, "changed_meanwhile")

    def test_rotation_keeps_the_old_secret_signing_for_the_overlap(self):
        first = self.register()
        endpoint_id = first["endpoint"]["endpoint_id"]
        rotated, new = webhook_endpoints.rotate(endpoint_id, operator="support", at="2027-04-12T10:00:00Z")
        self.assertNotEqual(new, first["secret"])
        self.assertEqual(webhook_endpoints.signing_secrets(endpoint_id, "2027-04-13T09:59:59Z"), [new, first["secret"]])
        self.assertEqual(webhook_endpoints.signing_secrets(endpoint_id, "2027-04-13T10:00:00Z"), [new])
        self.assertEqual(rotated["secret_hint"], f"whsec_...{new[-4:]}")


if __name__ == "__main__":
    unittest.main()
