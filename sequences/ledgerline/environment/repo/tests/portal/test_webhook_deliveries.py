"""Webhook deliveries: from a ledger event to signed attempts, retries, pulls and redeliveries
(services/webhooks/handler.py, webhook_deliveries.py), and what the merchant's verify() accepts."""

from __future__ import annotations

import json
import sys
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import portal_fakes  # noqa: E402
import webhook_deliveries  # noqa: E402
import webhook_endpoints  # noqa: E402
import webhook_samples  # noqa: E402
import webhook_topics  # noqa: E402
from common import timeutil  # noqa: E402
from ledgerline_client import webhooks as verifier  # noqa: E402

M, A, URL = "mer-example", "example-main", "https://hooks.example.com/ledgerline"


class DeliveryCase(unittest.TestCase):
    def setUp(self):
        self.world = portal_fakes.World()
        self.world.merchant(M, accounts=(A,))
        self.world.merchant("mer-devshop", accounts=("devshop-main",))
        answer = self.world.act(action="register", operator="support", merchant_id=M, url=URL)[1]
        self.endpoint_id, self.secret = answer["endpoint"]["endpoint_id"], answer["secret"]

    def tearDown(self):
        self.world.uninstall()


class FromEventsTest(DeliveryCase):
    def test_an_event_reaches_the_merchants_endpoint_signed(self):
        detail = webhook_samples.payout_sent(M, A, 7000)
        counts = self.world.event("PayoutSent", detail)
        self.assertEqual((counts["deliveries"], counts["delivered"]), (1, 1))
        sent = self.world.endpoints.received[0]
        self.assertEqual(sent["url"], URL)
        event = verifier.construct_event(sent["body"], sent["headers"], self.secret)
        self.assertEqual((event["topic"], event["data"]["amount"], event["merchant_id"]), ("payout.sent", 7000, M))
        self.assertEqual(sent["headers"]["Ledgerline-Event-Id"], event["id"])
        self.assertEqual(sent["headers"]["Ledgerline-Topic"], "payout.sent")
        self.assertEqual(sent["timeout"], float(webhook_topics.delivery_policy()["timeout_seconds"]))
        row = self.world.deliveries()[0]
        self.assertEqual((row["state"], row["attempts"]), ("delivered", 1))
        self.assertNotIn("body", row, "a delivered body is not kept")
        self.assertEqual(row["body_sha256"], webhook_deliveries.webhook_signing.body_digest(sent["body"]))


    def test_an_event_delivered_twice_by_the_bus_is_sent_once(self):
        detail = webhook_samples.payout_sent(M, A)
        self.world.event("PayoutSent", detail)
        counts = self.world.event("PayoutSent", dict(detail))
        self.assertEqual((counts["deliveries"], counts["repeats"]), (0, 1))
        self.assertEqual(len(self.world.endpoints.received), 1)


    def test_disabled_endpoints_get_nothing(self):
        self.world.act(action="disable", operator="support", endpoint_id=self.endpoint_id, reason="merchant migrating")
        self.world.event("PayoutSent", webhook_samples.payout_sent(M, A))
        self.assertEqual(self.world.endpoints.received, [])

    def test_an_event_lacking_a_field_is_recorded_not_sent(self):
        detail = webhook_samples.payout_sent(M, A)
        detail.pop("rail")
        handler = portal_fakes.webhooks_handler()
        with unittest.mock.patch.object(handler.events, "parse", lambda detail_type, d: d):
            counts = self.world.event("PayoutSent", detail)
        self.assertEqual(counts["incomplete"], 1)
        row = self.world.deliveries()[0]
        self.assertEqual((row["state"], row["missing"]), ("incomplete", ["rail"]))
        self.assertNotIn("body", row)
        self.assertEqual(self.world.endpoints.received, [])


class RetryTest(DeliveryCase):
    def test_failures_retry_on_the_schedule_then_fail(self):
        self.world.endpoints.answer(URL, 500)
        self.world.event("PayoutSent", webhook_samples.payout_sent(M, A))
        row = self.world.deliveries()[0]
        self.assertEqual((row["state"], row["attempts"], row["last_status"]), ("retrying", 1, 500))
        waits = webhook_topics.delivery_policy()["retry_after_minutes"]
        moment = row["next_attempt_at"]
        for attempt, wait in enumerate(waits, start=2):
            counts = webhook_deliveries.retry_due(moment)
            self.assertEqual(counts["attempted"], 1)
            row = self.world.deliveries()[0]
            self.assertEqual(row["attempts"], attempt)
            if attempt <= len(waits):
                expected = timeutil.iso_of(timeutil.parse_iso(moment) + timeutil.dt.timedelta(minutes=waits[attempt - 1]))
                self.assertEqual(row["next_attempt_at"], expected)
                moment = row["next_attempt_at"]
        self.assertEqual((row["state"], row["failed_because"]), ("failed", "attempts_exhausted"))
        self.assertIn("body", row, "a failed delivery keeps its body for a redelivery")
        self.assertEqual(webhook_deliveries.retry_due(timeutil.iso_of(timeutil.parse_iso(moment) + timeutil.dt.timedelta(days=9)))
                         ["attempted"], 0)

    def test_nothing_is_tried_before_it_is_due(self):
        self.world.endpoints.answer(URL, "timeout", 200)
        self.world.event("PayoutSent", webhook_samples.payout_sent(M, A))
        row = self.world.deliveries()[0]
        self.assertEqual(row["last_error"], "timeout")
        early = timeutil.iso_of(timeutil.parse_iso(row["next_attempt_at"]) - timeutil.dt.timedelta(seconds=1))
        self.assertEqual(webhook_deliveries.retry_due(early)["attempted"], 0)
        self.assertEqual(webhook_deliveries.retry_due(row["next_attempt_at"])["delivered"], 1)
        bodies = [r["body"] for r in self.world.endpoints.received]
        self.assertEqual(bodies[0], bodies[1], "a retry sends the same body")
        stamps = [verifier.parse_header(r["headers"]["Ledgerline-Signature"])[0] for r in self.world.endpoints.received]
        self.assertLess(stamps[0], stamps[1], "a retry is signed afresh")


    def test_an_endpoint_failing_for_days_is_disabled(self):
        self.world.endpoints.answer(URL, 500)
        self.world.event("PayoutSent", webhook_samples.payout_sent(M, A))
        first = webhook_endpoints.get(self.endpoint_id)["failing_since"]
        days = webhook_topics.delivery_policy()["disable_after_days"]
        later = timeutil.iso_of(timeutil.parse_iso(first) + timeutil.dt.timedelta(days=days))
        webhook_deliveries.retry_due(later)
        row = webhook_endpoints.get(self.endpoint_id)
        self.assertEqual(row["status"], "disabled")
        self.assertIn("failed", row["disabled_reason"])
        self.assertEqual(row["history"][-1]["by"], "ll-webhooks")


    def test_redeliver_a_failed_delivery(self):
        self.world.endpoints.answer(URL, 500)
        self.world.event("PayoutSent", webhook_samples.payout_sent(M, A))
        self.world.act(action="disable", operator="support", endpoint_id=self.endpoint_id, reason="maintenance window")
        row = self.world.deliveries()[0]
        webhook_deliveries.retry_due(row["next_attempt_at"])
        self.assertEqual(self.world.deliveries()[0]["failed_because"], "endpoint_disabled")
        ok, answer = self.world.act(action="redeliver", operator="support", delivery_id=row["delivery_id"])
        self.assertEqual(answer["error"], "endpoint_disabled")
        self.world.act(action="enable", operator="support", endpoint_id=self.endpoint_id)
        self.world.endpoints.answer(URL, 200)
        ok, answer = self.world.act(action="redeliver", operator="support", delivery_id=row["delivery_id"])
        self.assertTrue(ok, answer)
        self.assertEqual(answer["delivery"]["state"], "delivered")
        self.assertEqual(self.world.act(action="redeliver", operator="support", delivery_id=row["delivery_id"])[1]["error"],
                         "not_failed")


class SignatureTest(DeliveryCase):
    def test_rotation_signs_with_both_secrets_during_the_overlap(self):
        _, new = webhook_endpoints.rotate(self.endpoint_id, operator="support")
        self.world.event("PayoutSent", webhook_samples.payout_sent(M, A))
        sent = self.world.endpoints.received[0]
        header = sent["headers"]["Ledgerline-Signature"]
        self.assertEqual(len(verifier.parse_header(header)[1]), 2)
        verifier.verify(sent["body"], header, new)
        verifier.verify(sent["body"], header, self.secret)
        with self.assertRaises(verifier.SignatureError):
            verifier.verify(sent["body"], header, "whsec_someone-else")


class PullTest(DeliveryCase):
    def setUp(self):
        super().setUp()
        answer = self.world.act(action="register", operator="support", merchant_id=M, kind="pull", url="")[1]
        self.pull_id, self.pull_secret = answer["endpoint"]["endpoint_id"], answer["secret"]

    def test_pull_verify_ack(self):
        self.world.event("PayoutSent", webhook_samples.payout_sent(M, A))
        self.world.event("SettlementCompleted", webhook_samples.settlement_completed(M))
        ok, pulled = self.world.act(action="pull", endpoint_id=self.pull_id)
        self.assertTrue(ok, pulled)
        self.assertEqual(len(pulled["deliveries"]), 2)
        topics = set()
        for item in pulled["deliveries"]:
            topics.add(verifier.verify(item["body"], item["signature"], self.pull_secret)["topic"])
        self.assertEqual(topics, {"payout.sent", "settlement.completed"})
        ok, acked = self.world.act(action="ack", endpoint_id=self.pull_id, deliveries=[pulled["deliveries"][0]["delivery_id"],
                                                                                     "we_other:evt_x"])
        self.assertEqual((acked["acknowledged"], acked["unknown"]), (1, 1))
        self.assertEqual(len(self.world.act(action="pull", endpoint_id=self.pull_id)[1]["deliveries"]), 1)
        states = sorted(r["state"] for r in self.world.deliveries() if r["endpoint_id"] == self.pull_id)
        self.assertEqual(states, ["delivered", "waiting"])


class CaptureTopicTest(DeliveryCase):
    def test_payment_captured_carries_what_the_contract_lists(self):
        detail = webhook_samples.capture_posted(M, A, 2500)
        self.world.event("EntryPosted", detail)
        sent = self.world.endpoints.received[0]
        event = verifier.verify(sent["body"], sent["headers"]["Ledgerline-Signature"], self.secret)
        fields = webhook_topics.topic("payment.captured")["fields"]
        self.assertEqual(event["topic"], "payment.captured")
        self.assertEqual(sorted(event["data"]), sorted(f for f in fields if f in detail))
        self.assertEqual(json.loads(sent["body"])["data"]["amount"], 2500)


if __name__ == "__main__":
    unittest.main()
