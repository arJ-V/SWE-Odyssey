"""common/metrics.py: the EMF documents, the rules on names, dimensions and values, and reading them back."""

import json
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from common import metrics  # noqa: E402


class DocumentTest(unittest.TestCase):
    def test_document_is_embedded_metric_format(self):
        body = metrics.document("ll-payouts", {"PayoutsSent": 3, "MerchantsHeld": 0}, {"Schedule": "weekly"}, at_ms=1000)
        spec = body["_aws"]["CloudWatchMetrics"][0]
        self.assertEqual(body["_aws"]["Timestamp"], 1000)
        self.assertEqual(spec["Namespace"], "Ledgerline")
        self.assertEqual(spec["Dimensions"], [["Function"], ["Function", "Schedule"]])
        self.assertEqual(spec["Metrics"], [{"Name": "MerchantsHeld", "Unit": "Count"}, {"Name": "PayoutsSent", "Unit": "Count"}])
        self.assertEqual((body["Function"], body["Schedule"], body["PayoutsSent"], body["MerchantsHeld"]),
                         ("ll-payouts", "weekly", 3, 0))

    def test_without_dimensions_only_the_function(self):
        body = metrics.document("ll-console", {"ConsoleRequests": 1})
        self.assertEqual(body["_aws"]["CloudWatchMetrics"][0]["Dimensions"], [["Function"]])

    def test_units_come_from_the_catalog(self):
        body = metrics.document("ll-risk-rules", {"Duration": 12.5})
        self.assertEqual(body["_aws"]["CloudWatchMetrics"][0]["Metrics"], [{"Name": "Duration", "Unit": "Milliseconds"}])

    def test_every_catalogued_metric_has_a_known_unit_and_a_meaning(self):
        for name, (unit, meaning) in metrics.CATALOG.items():
            self.assertIn(unit, ("Count", "Milliseconds"), name)
            self.assertTrue(meaning.strip(), name)
            self.assertRegex(name, r"^[A-Z][A-Za-z]+$")


class RulesTest(unittest.TestCase):
    def refused(self, *args, **kwargs):
        with self.assertRaises(metrics.MetricError):
            metrics.document(*args, **kwargs)

    def test_unknown_metric_is_refused(self):
        self.refused("ll-payouts", {"PayoutsMade": 1})

    def test_unknown_dimension_is_refused(self):
        self.refused("ll-payouts", {"PayoutsSent": 1}, {"Merchant": "devshop"})

    def test_identifiers_are_never_dimension_values(self):
        for value in ("mer-example", "example-main", "example-main.pending", "payer_4242", "Weekly", "", "x" * 40):
            with self.subTest(value=value):
                self.refused("ll-payouts", {"PayoutsSent": 1}, {"Schedule": value})

    def test_short_words_are_dimension_values(self):
        for value in ("weekly", "on_demand", "platform_wallet", "trial_balance"):
            metrics.document("ll-payouts", {"PayoutsSent": 1}, {"Schedule": value})

    def test_values_are_counts_or_durations(self):
        for value in (-1, True, "3", None, [1]):
            with self.subTest(value=value):
                self.refused("ll-payouts", {"PayoutsSent": value})

    def test_function_names(self):
        self.refused("payouts", {"PayoutsSent": 1})
        self.refused("ll-Payouts", {"PayoutsSent": 1})
        self.refused("ll-payouts", {})

    def test_at_most_one_hundred_metrics_in_a_line(self):
        many = {f"M{n}": 1 for n in range(metrics.MAX_METRICS + 1)}
        with mock.patch.dict(metrics.CATALOG, {name: ("Count", "test") for name in many}):
            self.refused("ll-payouts", many)


class EmitTest(unittest.TestCase):
    def setUp(self):
        metrics.LOCAL.clear()
        self.addCleanup(metrics.LOCAL.clear)

    def test_outside_lambda_documents_are_kept_not_printed(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("AWS_LAMBDA_FUNCTION_NAME", None)
            with mock.patch("sys.stdout") as stdout:
                metrics.emit("ll-console", {"ConsoleRequests": 1}, Outcome="ok", Kind="api")
        stdout.write.assert_not_called()
        self.assertEqual(metrics.LOCAL[-1]["ConsoleRequests"], 1)
        self.assertEqual(metrics.LOCAL[-1]["Outcome"], "ok")

    def test_in_lambda_one_line_on_standard_output(self):
        written = []
        with mock.patch.dict(os.environ, {"AWS_LAMBDA_FUNCTION_NAME": "ll-console"}):
            with mock.patch("sys.stdout") as stdout:
                stdout.write.side_effect = written.append
                metrics.emit("ll-console", {"ConsoleRequests": 1})
        self.assertEqual(len(written), 1)
        self.assertTrue(written[0].endswith("\n"))
        self.assertEqual(json.loads(written[0])["Function"], "ll-console")
        self.assertEqual(len(metrics.LOCAL), 0)

    def test_a_sink_gets_the_line(self):
        lines = []
        metrics.emit("ll-webhooks", {"WebhooksFailed": 2}, sink=lines.append, Trigger="retry")
        self.assertEqual(json.loads(lines[0])["WebhooksFailed"], 2)

    def test_counts_of_an_answer(self):
        answer = {"delivered": 2, "failed": 0, "raised": ["a", "b", "c"]}
        self.assertEqual(metrics.counts_of(answer, {"WebhooksDelivered": "delivered", "WebhooksFailed": "failed",
                                                     "RiskAlertsRaised": "raised", "WebhooksRetrying": "retrying"}),
                         {"WebhooksDelivered": 2, "WebhooksFailed": 0, "RiskAlertsRaised": 3, "WebhooksRetrying": 0})

    def test_timed_publishes_duration_also_when_the_block_fails(self):
        lines = []
        with self.assertRaises(RuntimeError):
            with metrics.timed("ll-finance-reports", sink=lines.append, Kind="trial_balance") as values:
                values["ReportsRefused"] = 1
                raise RuntimeError("boom")
        body = json.loads(lines[0])
        self.assertGreaterEqual(body["Duration"], 0)
        self.assertEqual(body["ReportsRefused"], 1)


class ReadBackTest(unittest.TestCase):
    def test_lines_from_a_log_read_back(self):
        lines = []
        metrics.emit("ll-payouts", {"PayoutsSent": 3}, sink=lines.append, Schedule="weekly")
        metrics.emit("ll-payouts", {"PayoutsSent": 2}, sink=lines.append, Schedule="daily")
        metrics.emit("ll-payouts", {"PayoutsSent": 1}, sink=lines.append, Schedule="daily")
        log = ["START RequestId: 1", "[INFO] payout run 2027-04-19: 3 payouts", lines[0],
               json.dumps({"_aws": {"CloudWatchMetrics": [{"Namespace": "Other", "Dimensions": [[]], "Metrics": []}]}}),
               "{not json", lines[1], lines[2], "END RequestId: 1"]
        documents = metrics.read_lines(log)
        self.assertEqual(len(documents), 3)
        self.assertEqual(documents[0]["Schedule"], "weekly")
        self.assertEqual(metrics.sums(documents, "PayoutsSent"), {"all": 6})
        self.assertEqual(metrics.sums(documents, "PayoutsSent", by="Schedule"), {"weekly": 3, "daily": 3})
        self.assertEqual(metrics.sums(documents, "MerchantsHeld"), {})


if __name__ == "__main__":
    unittest.main()
