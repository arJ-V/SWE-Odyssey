"""ll-risk-rules: rules over ll-risk-feed's windows, alerts and decisions (services/risk_rules)."""

import json
import sys
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "tests" / "processor"))

import processor_fakes  # noqa: E402
import risk_alerts  # noqa: E402
import risk_contract  # noqa: E402
import risk_evaluate  # noqa: E402
import risk_windows  # noqa: E402

PAYER, OTHER = "card_test00007", "card_test00042"


class RiskTest(unittest.TestCase):
    """Rules over windows; whether the feed's keys agree with the contract is test_risk_contract's."""

    def setUp(self):
        self.world = processor_fakes.ProcessorWorld()
        self.addCleanup(self.world.uninstall)
        patch = mock.patch.object(risk_contract, "identity_problems", lambda: [])
        patch.start()
        self.addCleanup(patch.stop)

    def invoke(self, payload: dict) -> dict:
        answer = self.world.lambda_.invoke(FunctionName="ll-risk-rules", Payload=json.dumps(payload).encode())
        body = json.loads(answer["Payload"].read())
        self.assertNotIn("FunctionError", answer, body)
        return body

    def evaluate(self, through: str, hours: int = 1, **extra) -> dict:
        return self.invoke({"evaluate": dict({"through": through, "hours": hours}, **extra)})


class WindowsTest(RiskTest):
    def test_hours(self):
        self.assertEqual(risk_windows.hours_back("2027-04-14T01", 3), ["2027-04-13T23", "2027-04-14T00", "2027-04-14T01"])
        self.assertEqual(risk_windows.hours_between("2027-04-13T23", "2027-04-14T05"), 6)
        self.assertFalse(risk_windows.valid_hour("2027-04-14T24"))
        self.assertFalse(risk_windows.valid_hour("2027-04-14 01"))

    def test_mask_shows_the_last_four_only(self):
        self.assertEqual(risk_windows.mask("payer:card_test00007"), "payer:****0007")
        self.assertEqual(risk_windows.mask("payer:abc"), "payer:<3 characters>")

    def test_day_scope_reads_the_24_hours_ending_with_the_hour(self):
        self.world.signal(PAYER, "2027-04-12T15", ["mer-a"], 100)
        self.world.signal(PAYER, "2027-04-12T16", ["mer-a"], 100)
        self.world.signal(PAYER, "2027-04-13T15", ["mer-b", "mer-b"], 300)
        windows = risk_windows.Windows.for_hours(["2027-04-13T15"])
        measured = risk_windows.measure(windows.scope(f"payer:{PAYER}", "2027-04-13T15", "day"))
        self.assertEqual((measured["payments"], measured["amount"], measured["merchants"]), (3, 400, ["mer-a", "mer-b"]))
        self.assertEqual(measured["merchant_payments"], {"mer-a": 1, "mer-b": 2})


class EvaluateTest(RiskTest):
    def test_spread_and_burst_in_one_hour(self):
        self.world.signal(PAYER, "2027-04-13T15", ["mer-a", "mer-b", "mer-c"], 3000)
        self.world.signal(OTHER, "2027-04-13T15", ["mer-a"] * 6, 6000)
        answer = self.evaluate("2027-04-13T15")
        self.assertEqual(sorted(a.split(":")[0] for a in answer["raised"]), ["card_burst", "card_spread"])
        spread = risk_alerts.get(risk_evaluate.alert_id("card_spread", f"payer:{PAYER}", "2027-04-13T15"))
        self.assertEqual((spread["severity"], spread["merchants"], spread["shown"]), ("high", ["mer-a", "mer-b", "mer-c"],
                                                                                    "payer:****0007"))
        self.assertEqual(spread["history"][0]["action"], "raised")

    def test_an_hour_evaluated_again_raises_nothing_twice(self):
        self.world.signal(PAYER, "2027-04-13T15", ["mer-a", "mer-b", "mer-c"], 3000)
        first = self.evaluate("2027-04-13T15")
        again = self.evaluate("2027-04-13T16", hours=2)
        self.assertEqual(len(first["raised"]), 1)
        self.assertEqual((again["raised"], again["already_raised"]), ([], first["raised"]))

    def test_an_open_alert_suppresses_the_same_rule_and_card(self):
        for hour in ("2027-04-13T10", "2027-04-13T12", "2027-04-13T17"):
            self.world.signal(PAYER, hour, ["mer-a", "mer-b", "mer-c"], 3000)
        answer = self.evaluate("2027-04-13T17", hours=8, rules=["card_spread"])
        self.assertEqual([a.rsplit(":", 1)[1] for a in answer["raised"]], ["2027-04-13T10", "2027-04-13T17"])
        ids = {hour: risk_evaluate.alert_id("card_spread", f"payer:{PAYER}", hour) for hour in ("2027-04-13T10", "2027-04-13T12")}
        self.assertEqual(answer["suppressed"], [{"finding": ids["2027-04-13T12"], "by": ids["2027-04-13T10"]}])

    def test_a_decided_alert_does_not_suppress(self):
        self.world.signal(PAYER, "2027-04-13T10", ["mer-a", "mer-b", "mer-c"], 3000)
        first = self.evaluate("2027-04-13T10", rules=["card_spread"])
        self.invoke({"alert": {"action": "dismiss", "alert_id": first["raised"][0], "team": "risk", "reason": "known travel"}})
        self.world.signal(PAYER, "2027-04-13T12", ["mer-a", "mer-b", "mer-c"], 3000)
        self.assertEqual(len(self.evaluate("2027-04-13T12", rules=["card_spread"])["raised"]), 1)

    def test_day_rules(self):
        for n in range(15):
            self.world.signal(PAYER, f"2027-04-13T{n:02d}", ["mer-a"], 20000)
        answer = self.evaluate("2027-04-13T14", hours=15, rules=["card_day_velocity", "card_day_amount"])
        raised = sorted(a.split(":")[0] + "@" + a.rsplit(":", 1)[1] for a in answer["raised"])
        self.assertEqual(raised, ["card_day_amount@2027-04-13T12", "card_day_velocity@2027-04-13T14"])

    def test_dry_run_keeps_nothing_and_masks(self):
        self.world.signal(PAYER, "2027-04-13T15", ["mer-a", "mer-b", "mer-c"], 3000)
        answer = self.evaluate("2027-04-13T15", dry_run=True)
        self.assertEqual(answer["would_raise"][0]["shown"], "payer:****0007")
        self.assertNotIn(PAYER, json.dumps(answer))
        self.assertIsNone(risk_alerts.get(answer["raised"][0]))

    def test_refusals(self):
        self.assertEqual(self.evaluate("2027-04-13 15")["error"], "invalid_request")
        self.assertEqual(self.evaluate("2027-04-13T15", hours=0)["error"], "invalid_request")
        self.assertEqual(self.evaluate("2027-04-13T15", rules=["nope"])["error"], "invalid_request")

    def test_nothing_runs_while_the_contract_is_broken(self):
        self.world.signal(PAYER, "2027-04-13T15", ["mer-a", "mer-b", "mer-c"], 3000)
        with mock.patch.object(risk_contract, "rule_problems", lambda: ["the rules are broken"]):
            answer = self.evaluate("2027-04-13T15")
        self.assertEqual(answer["error"], "signals_contract_broken")
        self.assertEqual(risk_alerts.all_alerts(), [])


class DecisionTest(RiskTest):
    def setUp(self):
        super().setUp()
        self.world.signal(PAYER, "2027-04-13T15", ["mer-a", "mer-b", "mer-c"], 3000)
        self.alert_id = self.evaluate("2027-04-13T15")["raised"][0]

    def decide(self, action, team="risk", reason="looked at the card's history", **extra):
        return self.invoke({"alert": dict({"action": action, "alert_id": self.alert_id, "team": team, "reason": reason}, **extra)})

    def test_ack_then_escalate_with_the_hold(self):
        self.assertEqual(self.decide("ack")["alert"]["status"], "acknowledged")
        answer = self.decide("escalate", hold_id="hold_1", merchant_id="mer-b", case="RV-1")
        self.assertEqual((answer["alert"]["status"], answer["alert"]["hold_id"]), ("escalated", "hold_1"))
        self.assertNotIn("subject", answer["alert"])
        self.assertEqual(self.decide("reopen")["error"], "conflict")

    def test_refusals(self):
        self.assertEqual(self.decide("ack", team="finance-ops")["error"], "forbidden")
        self.assertEqual(self.decide("ack", reason="")["error"], "invalid_request")
        self.assertEqual(self.decide("escalate")["error"], "invalid_request")
        self.assertEqual(self.decide("escalate", hold_id="h", merchant_id="mer-z")["error"], "invalid_request")
        self.assertEqual(self.decide("reopen")["error"], "conflict")
        self.assertEqual(self.invoke({"alert": {"action": "ack", "alert_id": "nope", "team": "risk", "reason": "xxxxx"}})["error"],
                         "not_found")

    def test_dismiss_and_reopen_keep_the_history(self):
        self.decide("dismiss", reason="the cardholder travels")
        row = self.decide("reopen", reason="the same card again elsewhere")["alert"]
        self.assertEqual(row["status"], "open")
        self.assertEqual([h["action"] for h in row["history"]], ["raised", "dismiss", "reopen"])


if __name__ == "__main__":
    unittest.main()
