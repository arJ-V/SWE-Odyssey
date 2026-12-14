"""The exception workflow (processor_exceptions.py) through ll-processor-files and the plugins."""

import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import processor_fakes  # noqa: E402
import processor_exceptions  # noqa: E402

DAY = "2027-04-13"
REPORT = "charge_id,amount,currency,captured_at\n"


class WorkflowTest(unittest.TestCase):
    def setUp(self):
        self.world = processor_fakes.ProcessorWorld()
        self.addCleanup(self.world.uninstall)
        self.world.capture("example-main", "mer-example", 1250, f"{DAY}T09:00:00Z", fee=19, charge="ch_A")
        self.world.drop(f"reports/{DAY}.csv", REPORT + "ch_A,1300,USD,x\nch_B,700,USD,x\n")

    def act(self, exception_id, action, team="finance-ops", reason="checked with the processor", **extra):
        payload = {"exception": dict({"exception_id": exception_id, "action": action, "team": team, "reason": reason}, **extra)}
        answer = self.world.lambda_.invoke(FunctionName="ll-processor-files", Payload=json.dumps(payload).encode())
        return json.loads(answer["Payload"].read())

    def test_opened_with_its_facts_and_due_day(self):
        row = processor_exceptions.get("amount_differs:ch_A")
        self.assertEqual((row["status"], row["opened_on"], row["due_on"]), ("open", DAY, "2027-04-16"))
        self.assertEqual((row["facts"]["amount"], row["facts"]["captured"], row["merchant_id"]), (1300, 1250, "mer-example"))
        self.assertEqual(processor_exceptions.get("charge_missing:ch_B")["teams"], ["finance-ops"])

    def test_investigate_then_resolve(self):
        answer = self.act("amount_differs:ch_A", "investigate", assignee="dana")
        self.assertEqual((answer["exception"]["status"], answer["exception"]["assignee"]), ("investigating", "dana"))
        answer = self.act("amount_differs:ch_A", "resolve", reason="processor corrected its report")
        self.assertEqual(answer["exception"]["status"], "resolved")
        self.assertEqual([h["action"] for h in answer["exception"]["history"]], ["opened", "investigate", "resolve"])

    def test_refusals(self):
        self.assertEqual(self.act("amount_differs:ch_A", "investigate")["error"], "invalid_request")
        self.assertEqual(self.act("amount_differs:ch_A", "resolve", team="risk")["error"], "forbidden")
        self.assertEqual(self.act("amount_differs:ch_A", "resolve", reason="ok")["error"], "invalid_request")
        self.assertEqual(self.act("amount_differs:ch_A", "reopen")["error"], "conflict")
        self.assertEqual(self.act("amount_differs:ch_Q", "resolve")["error"], "not_found")
        self.assertEqual(self.act("amount_differs:ch_A", "close")["error"], "invalid_request")

    def test_accept_is_finance_ops_alone_and_survives_sightings(self):
        self.world.drop(f"disputes/{DAY}.csv", processor_fakes.dispute_file([
            {"dispute_id": "dp_1", "charge_id": "ch_Z", "amount": "1.00", "currency": "USD", "reason": "fraudulent",
             "status": "needs_response", "opened_on": DAY}]))
        self.assertEqual(self.act("dispute_charge_missing:dp_1", "accept", team="risk")["error"], "forbidden")
        self.assertEqual(self.act("dispute_charge_missing:dp_1", "investigate", team="risk", assignee="sam")["exception"]["status"],
                         "investigating")
        self.assertEqual(self.act("amount_differs:ch_A", "accept")["exception"]["status"], "accepted")
        self.world.drop("reports/2027-04-14.csv", REPORT + "ch_A,1300,USD,x\n")
        row = processor_exceptions.get("amount_differs:ch_A")
        self.assertEqual((row["status"], row["sightings"]), ("accepted", 2))

    def test_a_resolved_exception_found_again_is_reopened(self):
        self.act("charge_missing:ch_B", "resolve", reason="the processor will withdraw the line")
        self.world.drop("reports/2027-04-14.csv", REPORT + "ch_B,700,USD,x\n")
        row = processor_exceptions.get("charge_missing:ch_B")
        self.assertEqual((row["status"], row["opened_on"], row["history"][-1]["action"]), ("open", "2027-04-14", "reopened"))

    def test_aging_as_of_a_day(self):
        self.assertEqual(processor_exceptions.aging("2027-04-16")["overdue"], 0)
        found = processor_exceptions.aging("2027-04-17")
        self.assertEqual((found["open"], found["overdue"]), (2, 2))
        self.assertEqual(found["kinds"]["charge_missing"]["oldest"], DAY)
        self.assertEqual(processor_exceptions.aging("2027-04-12")["open"], 0)


class PluginTest(unittest.TestCase):
    def setUp(self):
        self.world = processor_fakes.ProcessorWorld()
        self.addCleanup(self.world.uninstall)
        self.cap = self.world.capture("example-main", "mer-example", 20000, f"{DAY}T09:00:00Z", fee=300, charge="ch_A")
        self.world.capture("example-main", "mer-example", 1000, f"{DAY}T10:00:00Z", fee=15, charge="ch_B")

    def test_files_fee_lines_and_chargebacks(self):
        self.world.drop(f"fees/{DAY}.csv", processor_fakes.fee_file([
            {"charge_id": "ch_A", "currency": "USD", "interchange": "1.90", "scheme_fee": "0.26", "processing_fee": "0.10",
             "total_fee": "2.26"}]))
        self.world.drop(f"disputes/{DAY}.csv", processor_fakes.dispute_file([
            {"dispute_id": "dp_1", "charge_id": "ch_A", "amount": "200.00", "currency": "USD", "reason": "fraudulent",
             "status": "needs_response", "opened_on": DAY}]))
        status, out, _ = processor_fakes.ledgerctl("processor-files", "show", f"fees/{DAY}.csv")
        self.assertEqual(status, 0)
        self.assertIn("margin 0.74 USD", out)
        status, out, _ = processor_fakes.ledgerctl("processor-files", "fee-lines", "--status", "matched")
        self.assertIn("1 line(s)", out)
        status, out, _ = processor_fakes.ledgerctl("chargebacks", "list")
        self.assertIn("disputed and open 200.00 USD, held for them 0.00 USD", out)
        status, out, _ = processor_fakes.ledgerctl("chargebacks", "show", "dp_1")
        self.assertIn("now: not_held", out)

    def test_exception_commands(self):
        self.world.drop(f"reports/{DAY}.csv", REPORT + "ch_Q,700,USD,x\n")
        status, out, _ = processor_fakes.ledgerctl("processor-exceptions", "list", "--open")
        self.assertIn("charge_missing:ch_Q", out)
        status, out, err = processor_fakes.ledgerctl("processor-exceptions", "investigate", "charge_missing:ch_Q",
                                                     "--assignee", "dana", "--as", "finance-ops", "--reason", "asked the processor")
        self.assertEqual(status, 0, err)
        status, _, err = processor_fakes.ledgerctl("processor-exceptions", "accept", "charge_missing:ch_Q", "--as", "risk",
                                                   "--reason", "not ours to accept")
        self.assertEqual(status, 1)
        self.assertIn("forbidden", err)
        status, out, _ = processor_fakes.ledgerctl("processor-exceptions", "aging", "--day", "2027-04-20")
        self.assertIn("1 past due", out)
        status, out, _ = processor_fakes.ledgerctl("processor-exceptions", "show", "charge_missing:ch_Q")
        self.assertIn("amount 7.00 USD", out)
        status, out, _ = processor_fakes.ledgerctl("processor-files", "list")
        self.assertIn(f"reports/{DAY}.csv", out)


if __name__ == "__main__":
    unittest.main()
