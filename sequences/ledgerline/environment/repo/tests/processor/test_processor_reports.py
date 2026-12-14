"""The processor's files (processor_formats.py, the file log), the fee and dispute reports against the ledger
(processor_fees.py, processor_chargebacks.py, processor_ledger.py) and the exceptions they open and clear."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import processor_fakes  # noqa: E402
import processor_exceptions  # noqa: E402
import processor_formats  # noqa: E402
import processor_ledger  # noqa: E402
import processor_store  # noqa: E402

DAY = "2027-04-13"


def fee_line(charge, total, parts=None, currency="USD"):
    parts = parts or (total, "0.00", "0.00")
    return {"charge_id": charge, "currency": currency, "interchange": parts[0], "scheme_fee": parts[1],
            "processing_fee": parts[2], "total_fee": total}


def dispute_line(dispute_id, charge, amount, status="needs_response", decided_on="", currency="USD"):
    return {"dispute_id": dispute_id, "charge_id": charge, "amount": amount, "currency": currency, "reason": "fraudulent",
            "status": status, "opened_on": "2027-04-10", "decided_on": decided_on}


class FormatsTest(unittest.TestCase):
    def test_columns_in_any_order_a_missing_one_refuses_the_file(self):
        rows, _ = processor_formats.read("fees/", "total_fee,charge_id,currency,interchange,scheme_fee,processing_fee,net\n"
                                                  "0.40,ch_A,usd,0.20,0.10,0.10,visa\n")
        self.assertEqual((rows[0]["currency"], rows[0]["net"], rows[0]["line"]), ("USD", "visa", 2))
        with self.assertRaises(processor_formats.FileRefused) as caught:
            processor_formats.read("fees/", "charge_id,currency,total_fee\nch_A,USD,0.40\n")
        self.assertEqual(caught.exception.code, "missing_columns")

    def test_bad_rows_are_reported_with_their_line(self):
        body = processor_formats.write("disputes/", [
            dispute_line("dp_1", "ch_1", "5.00"), dispute_line("dp_2", "ch_2", "5.00", "charge_refunded"),
            dispute_line("dp_3", "ch_3", "5.00", "won"), dispute_line("dp_4", "ch_4", "5.00", currency="US")])
        rows, problems = processor_formats.read("disputes/", body)
        self.assertEqual([r["dispute_id"] for r in rows], ["dp_1"])
        self.assertEqual([p["line"] for p in problems], [3, 4, 5])
        self.assertIn("decided_on", problems[1]["problem"])


class DerivedTypesTest(unittest.TestCase):
    def test_without_a_held_role_there_is_no_dispute_type(self):
        with processor_fakes.no_held_role():
            self.assertIsNone(processor_ledger.held_role())
            self.assertEqual(processor_ledger.dispute_stages(), {})

    def test_dispute_stages_are_read_from_the_legs(self):
        with processor_fakes.dispute_rules():
            stages = processor_ledger.dispute_stages()
        self.assertEqual({k: v for k, v in stages.items() if k.startswith("example_")},
                         {"example_hold": "held", "example_loss": "lost", "example_release": "released"})

    def test_a_refund_type_turns_the_capture_over(self):
        with processor_fakes.extra_rules(processor_fakes.REFUND_RULE):
            self.assertIn("example_reversal", processor_ledger.refund_types())
            self.assertNotIn("settlement", processor_ledger.refund_types())


class FeeReportTest(unittest.TestCase):
    def setUp(self):
        self.world = processor_fakes.ProcessorWorld()
        self.addCleanup(self.world.uninstall)
        self.cap = self.world.capture("example-main", "mer-example", 20000, f"{DAY}T09:00:00Z", fee=300, charge="ch_A")

    def drop(self, lines, day=DAY):
        return self.world.drop(f"fees/{day}.csv", processor_fakes.fee_file(lines))

    def test_a_matched_line_has_our_fee_and_the_margin(self):
        answer = self.drop([fee_line("ch_A", "2.15", ("1.90", "0.15", "0.10"))])
        self.assertEqual(answer["counts"]["matched"], 1)
        line = self.world.row("processor_fees", "ch_A")
        self.assertEqual((line["total_fee"], line["our_fee"], line["margin"]), (215, 300, 85))
        self.assertEqual(line["txn_ref"], self.cap["txn_ref"])

    def test_each_failing_check_has_its_status_and_exception(self):
        self.world.capture("example-main", "mer-example", 1000, f"{DAY}T09:30:00Z", fee=15, charge="ch_B", currency="EUR")
        self.world.capture("example-main", "mer-example", 1000, f"{DAY}T09:40:00Z", fee=15, charge="ch_C")
        answer = self.drop([fee_line("ch_A", "2.15", ("1.90", "0.15", "0.11")), fee_line("ch_B", "0.10"),
                            fee_line("ch_C", "0.10"), fee_line("ch_X", "0.10")])
        self.assertEqual(answer["counts"], {"matched": 1, "charge_missing": 1, "currency_differs": 1, "lines_differ": 1})
        kinds = sorted(row["kind"] for row in processor_exceptions.all_exceptions())
        self.assertEqual(kinds, ["fee_charge_missing", "fee_currency_differs", "fee_lines_differ"])

    def test_a_cost_above_our_fee_is_summarised_not_an_exception(self):
        self.drop([fee_line("ch_A", "3.50", ("3.25", "0.15", "0.10"))])
        line = self.world.row("processor_fees", "ch_A")
        self.assertEqual(line["margin"], -50)
        self.assertEqual(processor_exceptions.all_exceptions(), [])
        self.assertEqual(processor_store.get(f"fees/{DAY}.csv")["summary"]["mer-example"]["USD"]["below_cost"], 1)

    def test_an_amount_finer_than_the_minor_unit_is_a_problem_line(self):
        answer = self.drop([fee_line("ch_A", "2.155", ("2.155", "0.00", "0.00"))])
        self.assertEqual((answer["counts"]["matched"], answer["problems"]), (0, 1))

    def test_a_later_report_clears_what_it_finds_in_order(self):
        self.drop([fee_line("ch_A", "2.15", ("1.90", "0.15", "0.11"))])
        self.assertEqual(processor_exceptions.get("fee_lines_differ:ch_A")["status"], "open")
        answer = self.drop([fee_line("ch_A", "2.15", ("1.90", "0.15", "0.10"))], day="2027-04-14")
        row = processor_exceptions.get("fee_lines_differ:ch_A")
        self.assertEqual((row["status"], row["last_file"]), ("cleared", "fees/2027-04-14.csv"))
        self.assertEqual(answer["exceptions"], {"cleared": 1})

    def test_a_body_is_processed_once_a_resent_file_again(self):
        self.drop([fee_line("ch_A", "2.15")])
        self.assertTrue(self.drop([fee_line("ch_A", "2.15")])["already_processed"])
        self.drop([fee_line("ch_A", "2.16")])
        log = processor_store.get(f"fees/{DAY}.csv")
        self.assertEqual((log["times"], len(log["replaced"])), (2, 1))
        self.assertEqual(self.world.drop(f"fees/{DAY}.csv", "charge_id,total_fee\nch_A,1\n")["error"], "missing_columns")
        self.assertEqual(processor_store.get(f"fees/{DAY}.csv")["status"], "refused")
        answer = processor_fakes.processor_handler().lambda_handler({"reprocess": "fees/2027-01-01.csv"}, None)
        self.assertEqual(answer["error"], "not_found")

    def test_amounts_of_two_currencies_are_never_added(self):
        self.world.capture("other-eu", "mer-example", 1000, f"{DAY}T10:00:00Z", fee=15, charge="ch_E", currency="EUR")
        self.drop([fee_line("ch_A", "2.15"), fee_line("ch_E", "0.12", currency="EUR")])
        summary = processor_store.get(f"fees/{DAY}.csv")["summary"]["mer-example"]
        self.assertEqual(sorted(summary), ["EUR", "USD"])
        self.assertEqual((summary["USD"]["processor_fee"], summary["EUR"]["processor_fee"]), (215, 12))


class DisputeReportTest(unittest.TestCase):
    def setUp(self):
        self.world = processor_fakes.ProcessorWorld()
        self.addCleanup(self.world.uninstall)
        self.cap = self.world.capture("example-main", "mer-example", 20000, "2027-04-09T09:00:00Z", fee=300, charge="ch_A")

    def drop(self, lines, day=DAY):
        return self.world.drop(f"disputes/{day}.csv", processor_fakes.dispute_file(lines))

    def test_without_a_held_account_nothing_is_held(self):
        with processor_fakes.no_held_role():
            answer = self.drop([dispute_line("dp_1", "ch_A", "200.00")])
        self.assertFalse(answer["holds_supported"])
        self.assertEqual(answer["counts"], {"not_held": 1})
        self.assertEqual(answer["totals"]["USD"], {"disputed_open": 20000, "held_for_open": 0, "held": 0, "disputes": 1})
        self.assertEqual(processor_exceptions.get("dispute_not_held:dp_1")["status"], "open")

    def test_holds_are_counted_by_dispute(self):
        with processor_fakes.dispute_rules():
            self.world.posting(self.cap, "example_hold", 20000, "2027-04-10T10:00:00Z", dispute_id="dp_1")
            other = self.world.capture("example-main", "mer-example", 5000, "2027-04-09T10:00:00Z", fee=75, charge="ch_B")
            self.world.posting(other, "example_hold", 4000, "2027-04-10T11:00:00Z", dispute_id="dp_2")
            answer = self.drop([dispute_line("dp_1", "ch_A", "200.00"), dispute_line("dp_2", "ch_B", "50.00")])
        self.assertEqual(answer["counts"], {"held": 1, "hold_differs": 1})
        self.assertEqual(answer["totals"]["USD"]["held_for_open"], 24000)
        self.assertEqual(self.world.row("processor_disputes", "dp_2")["held"], 4000)
        self.assertEqual(processor_exceptions.get("dispute_hold_differs:dp_2")["status"], "open")

    def test_decisions_must_be_posted(self):
        with processor_fakes.dispute_rules():
            self.world.posting(self.cap, "example_hold", 20000, "2027-04-10T10:00:00Z", dispute_id="dp_1")
            first = self.drop([dispute_line("dp_1", "ch_A", "200.00", "won", "2027-04-13")])
            self.world.posting(self.cap, "example_release", 20000, "2027-04-13T12:00:00Z", dispute_id="dp_1")
            second = self.drop([dispute_line("dp_1", "ch_A", "200.00", "won", "2027-04-13")], day="2027-04-14")
        self.assertEqual(first["counts"], {"decision_not_posted": 1})
        self.assertEqual(second["counts"], {"released": 1})
        self.assertEqual(processor_exceptions.get("dispute_decision_not_posted:dp_1")["status"], "cleared")

    def test_a_loss_is_posted_when_held_money_left_for_the_processor(self):
        with processor_fakes.dispute_rules():
            self.world.posting(self.cap, "example_hold", 20000, "2027-04-10T10:00:00Z", dispute_id="dp_1")
            self.world.posting(self.cap, "example_loss", 20000, "2027-04-13T10:00:00Z", dispute_id="dp_1", fee=1500)
            answer = self.drop([dispute_line("dp_1", "ch_A", "200.00", "lost", "2027-04-13")])
        self.assertEqual(answer["counts"], {"lost_posted": 1})
        self.assertEqual(answer["totals"]["USD"]["held"], 0)

    def test_an_unknown_charge_and_another_currency(self):
        self.world.capture("other-eu", "mer-example", 1000, "2027-04-09T10:00:00Z", fee=15, charge="ch_E", currency="EUR")
        answer = self.drop([dispute_line("dp_1", "ch_Z", "1.00"), dispute_line("dp_2", "ch_E", "10.00")])
        self.assertEqual(answer["counts"], {"charge_missing": 1, "currency_differs": 1})
        self.assertEqual(sorted(r["kind"] for r in processor_exceptions.all_exceptions()),
                         ["dispute_charge_missing", "dispute_currency_differs"])


class SettlementReportTest(unittest.TestCase):
    def setUp(self):
        self.world = processor_fakes.ProcessorWorld()
        self.addCleanup(self.world.uninstall)
        self.world.capture("example-main", "mer-example", 1250, f"{DAY}T09:00:00Z", fee=19, charge="ch_A")

    def test_recon_rows_as_before_and_exceptions_for_the_failures(self):
        body = "charge_id,amount,currency,captured_at\nch_A,1250,USD,x\nch_B,700,USD,x\n"
        answer = self.world.drop(f"reports/{DAY}.csv", body)
        self.assertEqual(answer["counts"], {"matched": 1, "missing": 1, "amount_differs": 0})
        self.assertEqual(self.world.row("processor_recon", "ch_B")["status"], "missing")
        self.assertEqual(processor_exceptions.get("charge_missing:ch_B")["status"], "open")
        self.world.capture("example-main", "mer-example", 700, f"{DAY}T09:30:00Z", fee=11, charge="ch_B")
        self.world.drop("reports/2027-04-14.csv", body)
        self.assertEqual(processor_exceptions.get("charge_missing:ch_B")["status"], "cleared")


if __name__ == "__main__":
    unittest.main()
