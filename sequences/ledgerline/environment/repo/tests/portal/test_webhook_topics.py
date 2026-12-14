"""contracts/webhooks/topics.yaml and the payloads made from ledger events (services/webhooks/webhook_topics.py)."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

import portal_fakes  # noqa: E402,F401  (puts services/webhooks on the module path)
import webhook_samples  # noqa: E402
import webhook_topics  # noqa: E402
from common import registry  # noqa: E402

M, A = "mer-example", "example-main"


class ContractTest(unittest.TestCase):

    def test_contract_agrees_with_the_event_catalog(self):
        """Every topic is made from a catalogued event and names only properties of its current
        schema (what `ledgerctl webhooks check` reports)."""
        self.assertEqual(webhook_topics.problems(), [])


    def test_problems_name_what_is_wrong(self):
        broken = dict(registry.load_yaml(webhook_topics.CONTRACT))
        broken["topics"] = dict(broken["topics"], **{
            "made.up": {"event": "NoSuchEvent", "merchant": "merchant_id", "object": "txn_ref", "fields": ["txn_ref"]},
            "payout.extra": {"event": "PayoutSent", "merchant": "merchant_id", "object": "txn_ref",
                             "fields": ["txn_ref", "not_a_field"], "optional": ["elsewhere"]}})
        with mock.patch.object(webhook_topics, "contract", lambda: broken):
            found = "\n".join(webhook_topics.problems())
        self.assertIn("topics.made.up: event NoSuchEvent is not in the event catalog", found)
        self.assertIn("topics.payout.extra: not_a_field is not in PayoutSent", found)
        self.assertIn("optional field elsewhere is not in its fields", found)


class PayloadTest(unittest.TestCase):
    def test_payload_carries_the_topics_fields_from_the_detail(self):
        detail = webhook_samples.payout_sent(M, A, 7000)
        made = webhook_topics.payloads("PayoutSent", detail, "2027-04-12T06:00:05Z")
        self.assertEqual(len(made), 1)
        payload = made[0]["payload"]
        definition = webhook_topics.topic("payout.sent")
        self.assertEqual(payload["topic"], "payout.sent")
        self.assertEqual(payload["merchant_id"], M)
        self.assertEqual(set(payload["data"]), {f for f in definition["fields"] if f in detail})
        self.assertEqual(payload["data"]["amount"], 7000)
        self.assertEqual(webhook_topics.envelope_errors(payload), [])
        self.assertEqual(made[0]["source"], f"PayoutSent:{detail['txn_ref']}")

    def test_the_same_object_is_the_same_event(self):
        detail = webhook_samples.payout_sent(M, A, txn_ref="pay_00000000000000000042")
        first = webhook_topics.payloads("PayoutSent", detail, "2027-04-12T06:00:05Z")[0]
        again = webhook_topics.payloads("PayoutSent", dict(detail), "2027-04-12T06:09:00Z")[0]
        self.assertEqual(first["event_id"], again["event_id"])
        other = webhook_topics.payloads("PayoutSent", dict(detail, txn_ref="pay_00000000000000000043"), "2027-04-12T06:09:00Z")[0]
        self.assertNotEqual(first["event_id"], other["event_id"])

    def test_when_narrows_the_event(self):
        for name, definition in webhook_topics.topics().items():
            if not definition.get("when"):
                continue
            field, wanted = next(iter(definition["when"].items()))
            detail = {field: f"not-{wanted}", "merchant_id": M}
            self.assertNotIn(name, [n for n, _ in webhook_topics.matching(definition["event"], detail)])
            self.assertIn(name, [n for n, _ in webhook_topics.matching(definition["event"], dict(detail, **{field: wanted}))])

    def test_a_missing_field_makes_no_payload(self):
        detail = webhook_samples.payout_sent(M, A)
        detail.pop("rail")
        made = webhook_topics.payloads("PayoutSent", detail, "2027-04-12T06:00:05Z")[0]
        self.assertEqual(made["missing"], ["rail"])
        self.assertNotIn("payload", made)
        detail = webhook_samples.payout_sent(M, A)
        detail.pop("run_id", None)
        made = webhook_topics.payloads("PayoutSent", detail, "2027-04-12T06:00:05Z")[0]
        self.assertNotIn("run_id", made["payload"]["data"], "run_id is optional")

    def test_nothing_is_added_to_what_the_producer_published(self):
        detail = webhook_samples.settlement_completed(M)
        payload = webhook_topics.payloads("SettlementCompleted", detail, "2027-04-12T02:00:00Z")[0]["payload"]
        self.assertTrue(set(payload["data"]) <= set(detail))
        self.assertEqual(payload["data"]["nets"], detail["nets"])


if __name__ == "__main__":
    unittest.main()
