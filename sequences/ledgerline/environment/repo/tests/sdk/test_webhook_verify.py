"""ledgerline_client.webhooks: what merchants verify, against what ll-webhooks signs
(services/webhooks/webhook_signing.py)."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import sdk_fakes  # noqa: E402

sys.path.append(str(sdk_fakes.REPO / "services" / "webhooks"))
sys.path.insert(0, str(sdk_fakes.REPO))

import webhook_signing  # noqa: E402
import webhook_topics  # noqa: E402

from ledgerline_client import webhooks  # noqa: E402

SECRET, OLD = "whsec_" + "a" * 43, "whsec_" + "b" * 43
NOW = 1_807_000_000


def signed(body: bytes = b'{"id":"evt_1","topic":"payout.sent","data":{}}', secrets=(SECRET,), at: int = NOW):
    return body, webhook_signing.header(list(secrets), at, body)


class VerifyTest(unittest.TestCase):
    def test_what_the_function_signs_verifies(self):
        body, header = signed()
        self.assertEqual(webhooks.verify(body, header, SECRET, now=NOW + 3)["id"], "evt_1")
        self.assertEqual(webhooks.verify(body.decode(), header, [SECRET], now=NOW)["topic"], "payout.sent")

    def test_the_headers_agree(self):
        self.assertEqual(webhooks.HEADER, webhook_signing.HEADER)
        self.assertEqual(webhooks.SCHEME, webhook_signing.SCHEME)
        self.assertEqual(webhooks.DEFAULT_TOLERANCE, webhook_topics.delivery_policy()["signature_tolerance_seconds"])

    def test_a_changed_body_fails(self):
        body, header = signed()
        with self.assertRaises(webhooks.SignatureError) as raised:
            webhooks.verify(body.replace(b"payout", b"refund"), header, SECRET, now=NOW)
        self.assertEqual(raised.exception.reason, "mismatch")


    def test_the_wrong_secret_fails(self):
        body, header = signed()
        with self.assertRaises(webhooks.SignatureError):
            webhooks.verify(body, header, OLD, now=NOW)

    def test_old_and_future_timestamps_fail(self):
        body, header = signed()
        for moment in (NOW + 301, NOW - 301):
            with self.assertRaises(webhooks.SignatureError) as raised:
                webhooks.verify(body, header, SECRET, now=moment)
            self.assertEqual(raised.exception.reason, "timestamp_outside_tolerance")
        self.assertTrue(webhooks.verify(body, header, SECRET, now=NOW + 3600, tolerance=0))

    def test_rotation_either_secret(self):
        body, header = signed(secrets=(SECRET, OLD))
        webhooks.verify(body, header, OLD, now=NOW)
        webhooks.verify(body, header, [SECRET], now=NOW)
        body, header = signed(secrets=(SECRET,))
        webhooks.verify(body, header, [OLD, SECRET], now=NOW)

    def test_malformed_headers(self):
        body, _ = signed()
        for header, reason in (("", "malformed_header"), ("v1=abc", "malformed_header"), ("t=x,v1=abc", "malformed_header"),
                               (f"t={NOW}", "no_signature"), (f"t={NOW},v0=abc", "no_signature")):
            with self.assertRaises(webhooks.SignatureError) as raised:
                webhooks.verify(body, header, SECRET, now=NOW)
            self.assertEqual(raised.exception.reason, reason, header)

    def test_a_signed_body_that_is_not_an_event(self):
        body, header = signed(b"[1, 2]")
        with self.assertRaises(webhooks.SignatureError) as raised:
            webhooks.verify(body, header, SECRET, now=NOW)
        self.assertEqual(raised.exception.reason, "invalid_body")


    def test_sign_and_signature_header_match_the_function(self):
        body = b'{"id":"evt_2","topic":"t"}'
        self.assertEqual(webhooks.sign(body, SECRET, NOW), webhook_signing.signature(SECRET, NOW, body))
        self.assertEqual(webhooks.signature_header(body, [SECRET, OLD], NOW), webhook_signing.header([SECRET, OLD], NOW, body))


if __name__ == "__main__":
    unittest.main()
