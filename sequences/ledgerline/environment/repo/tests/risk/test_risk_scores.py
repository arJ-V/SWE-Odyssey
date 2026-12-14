"""Merchant risk scores (services/risk_rules/risk_scores.py) and the risk plugins of bin/ledgerctl."""

import json
import sys
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "tests" / "processor"))

import processor_fakes  # noqa: E402
import risk_contract  # noqa: E402
import risk_evaluate  # noqa: E402
import risk_scores  # noqa: E402
from common import settings  # noqa: E402

DAY = "2027-04-13"
PAYER = "card_test00007"


class ScoresTest(unittest.TestCase):
    def setUp(self):
        self.world = processor_fakes.ProcessorWorld()
        self.addCleanup(self.world.uninstall)
        patch = mock.patch.object(risk_contract, "identity_problems", lambda: [])
        patch.start()
        self.addCleanup(patch.stop)
        self.world.merchant("mer-example", accounts=["example-main"])
        self.world.merchant("mer-quiet", accounts=["quiet-main"])
        self.world.merchant("mer-gone", accounts=["gone-main"], status="closed")
        self.captures = [self.world.capture("example-main", "mer-example", 1000 + n, f"2027-04-{1 + n % 12:02d}T10:00:00Z",
                                            fee=15, charge=f"ch_{n:03d}") for n in range(40)]
        self.world.capture("quiet-main", "mer-quiet", 5000, "2027-04-02T10:00:00Z", fee=75)

    def score(self, **request) -> dict:
        payload = {"scores": dict({"day": DAY, "rows": True}, **request)}
        answer = self.world.lambda_.invoke(FunctionName="ll-risk-rules", Payload=json.dumps(payload).encode())
        return json.loads(answer["Payload"].read())

    def row(self, answer: dict, merchant: str) -> dict:
        return next(r for r in answer["rows"] if r["merchant_id"] == merchant)

    def test_a_quiet_merchant_is_low_and_closed_ones_are_not_scored(self):
        answer = self.score()
        self.assertEqual(answer["skipped_closed"], ["mer-gone"])
        quiet = self.row(answer, "mer-quiet")
        self.assertEqual((quiet["score"], quiet["band"]), (0, "low"))
        self.assertEqual(quiet["components"]["dispute_rate"]["points"], 0)
        self.assertEqual(self.world.row(risk_scores.TABLE, "mer-quiet", DAY)["band"], "low")

    def test_disputes_from_reports_and_from_the_ledger_count_once(self):
        lines = [{"dispute_id": f"dp_{n}", "charge_id": f"ch_{n:03d}", "amount": "1.00", "currency": "USD",
                  "reason": "fraudulent", "status": "needs_response", "opened_on": "2027-04-12"} for n in range(3)]
        with processor_fakes.dispute_rules():
            self.world.posting(self.captures[0], "example_hold", 100, "2027-04-12T11:00:00Z", dispute_id="dp_0")
            self.world.posting(self.captures[5], "example_hold", 100, "2027-04-12T11:00:00Z", dispute_id="dp_9")
            self.world.drop(f"disputes/{DAY}.csv", processor_fakes.dispute_file(lines))
            answer = self.score()
        rate = self.row(answer, "mer-example")["components"]["dispute_rate"]
        self.assertEqual((rate["disputes"], rate["captures"], rate["bps"]), (4, 40, 1000))
        self.assertEqual(rate["points"], 40)
        part = self.row(answer, "mer-example")["components"]["processor_exceptions"]
        self.assertEqual(part["open"], 2)

    def test_too_few_captures_earn_no_rate_points(self):
        lines = [{"dispute_id": "dp_q", "charge_id": "ch_q", "amount": "50.00", "currency": "USD", "reason": "fraudulent",
                  "status": "needs_response", "opened_on": "2027-04-12"}]
        self.world.capture("quiet-main", "mer-quiet", 5000, "2027-04-03T10:00:00Z", fee=75, charge="ch_q")
        self.world.drop(f"disputes/{DAY}.csv", processor_fakes.dispute_file(lines))
        rate = self.row(self.score(), "mer-quiet")["components"]["dispute_rate"]
        self.assertEqual((rate["disputes"], rate["bps"], rate["points"]), (1, 5000, 0))

    def test_refunds_are_read_from_the_rules(self):
        with processor_fakes.extra_rules(processor_fakes.REFUND_RULE):
            for capture in self.captures[:8]:
                self.world.posting(capture, "example_reversal", 500, "2027-04-12T12:00:00Z")
            answer = self.score()
        rate = self.row(answer, "mer-example")["components"]["refund_rate"]
        self.assertEqual((rate["refunds"], rate["bps"], rate["points"]), (8, 2000, 15))

    def test_card_alerts_and_risk_review(self):
        self.world.signal(PAYER, "2027-04-12T15", ["mer-example", "mer-quiet", "mer-other"], 3000)
        self.world.lambda_.invoke(FunctionName="ll-risk-rules",
                                  Payload=json.dumps({"evaluate": {"through": "2027-04-12T15"}}).encode())
        self.world.dynamodb.put(settings.HOLDS_TABLE, {"hold_id": "hold_r", "merchant_id": "mer-quiet", "placed_by": "risk",
                                                      "placed_at": "2027-04-01T09:00:00Z", "active": True, "reason": "review"})
        self.world.dynamodb.put(settings.HOLDS_TABLE, {"hold_id": "hold_f", "merchant_id": "mer-example",
                                                      "placed_by": "finance-ops", "placed_at": "2027-04-01T09:00:00Z",
                                                      "active": True, "reason": "finance"})
        answer = self.score()
        quiet, example = self.row(answer, "mer-quiet"), self.row(answer, "mer-example")
        self.assertEqual(quiet["components"]["card_alerts"], {"alerts": 1, "points": 10})
        self.assertEqual(quiet["components"]["risk_review"]["points"], 20)
        self.assertEqual((quiet["score"], quiet["band"]), (30, "elevated"))
        self.assertEqual(example["components"]["risk_review"]["active"], 0)

    def test_a_dismissed_alert_does_not_count(self):
        self.world.signal(PAYER, "2027-04-12T15", ["mer-example", "mer-quiet", "mer-other"], 3000)
        self.world.lambda_.invoke(FunctionName="ll-risk-rules",
                                  Payload=json.dumps({"evaluate": {"through": "2027-04-12T15"}}).encode())
        alert_id = risk_evaluate.alert_id("card_spread", f"payer:{PAYER}", "2027-04-12T15")
        self.world.lambda_.invoke(FunctionName="ll-risk-rules", Payload=json.dumps({"alert": {
            "action": "dismiss", "alert_id": alert_id, "team": "risk", "reason": "a known reseller"}}).encode())
        self.assertEqual(self.row(self.score(), "mer-quiet")["components"]["card_alerts"]["alerts"], 0)

    def test_previous_band_and_preview(self):
        self.score(day="2027-04-12")
        self.world.dynamodb.put(settings.HOLDS_TABLE, {"hold_id": "hold_r", "merchant_id": "mer-quiet", "placed_by": "risk",
                                                      "placed_at": "2027-04-12T09:00:00Z", "active": True, "reason": "review"})
        self.world.dynamodb.put(settings.HOLDS_TABLE, {"hold_id": "hold_r2", "merchant_id": "mer-quiet", "placed_by": "risk",
                                                      "placed_at": "2027-04-12T09:00:00Z", "active": True, "reason": "review"})
        preview = self.score(keep=False)
        self.assertIsNone(self.world.row(risk_scores.TABLE, "mer-quiet", DAY))
        answer = self.score()
        self.assertEqual(self.row(preview, "mer-quiet")["score"], self.row(answer, "mer-quiet")["score"])
        quiet = self.row(answer, "mer-quiet")
        self.assertEqual((quiet["previous_band"], quiet["previous_day"]), ("low", "2027-04-12"))
        self.assertEqual(quiet["band"], "elevated")
        self.assertIn("mer-quiet", answer["band_changed"])


class RiskPluginTest(unittest.TestCase):
    def setUp(self):
        self.world = processor_fakes.ProcessorWorld()
        self.addCleanup(self.world.uninstall)
        patch = mock.patch.object(risk_contract, "identity_problems", lambda: [])
        patch.start()
        self.addCleanup(patch.stop)
        self.world.merchant("mer-a", accounts=["a-main"])
        self.world.merchant("mer-b", accounts=["b-main"])
        self.world.signal(PAYER, "2027-04-13T15", ["mer-a", "mer-b", "mer-c"], 3000)

    def test_run_list_show(self):
        status, out, err = processor_fakes.ledgerctl("risk-rules", "run", "--through", "2027-04-13T15")
        self.assertEqual(status, 0, err)
        self.assertIn("raised 1", out)
        status, out, _ = processor_fakes.ledgerctl("risk-alerts", "list")
        self.assertIn("payer:****0007", out)
        self.assertNotIn(PAYER, out)
        alert_id = risk_evaluate.alert_id("card_spread", f"payer:{PAYER}", "2027-04-13T15")
        status, out, _ = processor_fakes.ledgerctl("risk-alerts", "show", alert_id)
        self.assertEqual(status, 0)
        self.assertIn("mer-a (1)", out)
        self.assertNotIn(PAYER, out)
        status, out, _ = processor_fakes.ledgerctl("risk-alerts", "list", "--json")
        self.assertNotIn(PAYER, out)

    def test_escalate_places_the_hold_through_the_console_first(self):
        processor_fakes.ledgerctl("risk-rules", "run", "--through", "2027-04-13T15")
        alert_id = risk_evaluate.alert_id("card_spread", f"payer:{PAYER}", "2027-04-13T15")
        calls = []

        def console(method, path, body, operator):
            calls.append((method, path, body, operator))
            return {"hold_id": "hold_x1", **body}
        from common import console_cli
        with mock.patch.object(console_cli, "api", console):
            status, out, err = processor_fakes.ledgerctl("risk-alerts", "escalate", alert_id, "--merchant", "mer-b",
                                                         "--case", "RV-9", "--as", "risk", "--reason", "card testing pattern")
        self.assertEqual(status, 0, err)
        self.assertEqual(calls[0][:2], ("POST", "/holds"))
        self.assertEqual((calls[0][2]["merchant_id"], calls[0][2]["case"], calls[0][3]), ("mer-b", "RV-9", "risk"))
        self.assertNotIn(PAYER, calls[0][2]["reason"])
        status, out, _ = processor_fakes.ledgerctl("risk-alerts", "list", "--status", "escalated")
        self.assertIn("hold_x1", out)

    def test_scores_check_and_list(self):
        for argv, expected in ((("risk-scores", "run", "--day", DAY), "merchant(s) scored"),
                               (("risk-scores", "list", "--day", DAY), "mer-a"), (("risk-rules", "list"), "card_spread"),
                               (("risk-rules", "check"), "usable"), (("risk-rules", "check", "--deployed"), "usable")):
            status, out, err = processor_fakes.ledgerctl(*argv)
            self.assertEqual(status, 0, err)
            self.assertIn(expected, out)


if __name__ == "__main__":
    unittest.main()
