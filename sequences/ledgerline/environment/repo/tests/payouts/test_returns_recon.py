"""ll-payout-returns against the fakes: returns, acknowledgements, notes through the maintenance path,
finance's decisions."""

import datetime as dt
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import payout_fakes  # noqa: E402
import inbound  # noqa: E402

SENT = "2027-04-12T06:04:00Z"
RETURNED = dt.date(2027, 4, 14)


class Base(unittest.TestCase):
    def setUp(self):
        self.world = payout_fakes.World()
        self.addCleanup(self.world.uninstall)
        self.world.merchant("mer-example", accounts=["example-main", "example-eu"])
        self.world.merchant("mer-devshop", accounts=["devshop-main"], rail="platform_wallet")
        self.pay = self.world.payout("example-main", "mer-example", 125000, posted_at=SENT, run_id="2027-04-12")
        self.other = self.world.payout("example-eu", "mer-example", 4000, posted_at=SENT, run_id="2027-04-12")
        self.wallet = self.world.payout("devshop-main", "mer-devshop", 2550, posted_at=SENT, run_id="2027-04-12",
                                        rail="platform_wallet")
        self.handler = payout_fakes.returns_handler()

    def deliver(self, key: str, text: str) -> dict:
        self.world.s3.put_object(Bucket="ll-bank-inbound", Key=key, Body=text.encode())
        return self.handler.lambda_handler({"Records": [{"s3": {"bucket": {"name": "ll-bank-inbound"},
                                                                "object": {"key": key}}}]}, None)

    def report(self, key: str) -> dict:
        return json.loads(self.world.s3.text("ll-payout-files", f"bank-files/{key}.json"))

    def returns_file(self, *lines, key="bank/returns/20270414-1.txt") -> str:
        text = inbound.bank_returns_text(RETURNED, "B0414-1", [dict(dict(zip(("ref", "account_id", "amount", "reason"), line)),
                                                                     currency="USD", returned_on=RETURNED.isoformat())
                                                                for line in lines])
        self.deliver(key, text)
        return key

    def row(self, return_id: str) -> dict:
        return self.world.dynamodb.row("payout_returns", return_id)


class ReturnsTest(Base):
    def test_a_return_waits_for_finance_and_notes_the_payout(self):
        key = self.returns_file((self.pay, "example-main", 125000, "AC04"))
        row = self.row(self.pay)
        self.assertEqual((row["status"], row["action"], row["reason"], row["kind"]), ("waiting", "merchant_action", "AC04", "return"))
        self.assertEqual((row["payout_ref"], row["merchant_id"], row["amount"], row["currency"]),
                         (self.pay, "mer-example", 125000, "USD"))
        self.assertEqual(row["checks"], [])
        notes = self.world.maintenance_requests()
        self.assertEqual(sorted(n["client_ref"] for n in notes), [f"pr-{self.pay}-paidout", f"pr-{self.pay}-payable"])
        self.assertTrue(all(n["operation"] == "annotate" and "AC04 (account closed)" in n["note"] for n in notes))
        self.assertEqual({n["_attributes"]["MessageGroupId"] for n in notes}, {"example-main"})
        self.assertEqual(self.world.dynamodb.row("payout_recon", self.pay)["status"], "returned")
        self.assertEqual(self.report(key)["returns"]["counts"], {"recorded": 1})

    def test_a_reason_the_rail_retries_is_ready_at_once(self):
        self.returns_file((self.pay, "example-main", 125000, "TM01"))
        self.assertEqual(self.row(self.pay)["status"], "ready")

    def test_reading_a_file_again_changes_nothing(self):
        key = self.returns_file((self.pay, "example-main", 125000, "AC04"))
        first = self.row(self.pay)
        sent = len(self.world.sqs.sent)
        answer = self.handler.lambda_handler({"action": "reprocess", "key": key}, None)
        self.assertEqual(answer["returns"]["counts"], {"already_recorded": 1})
        self.assertEqual(self.row(self.pay), first)
        self.assertEqual(len(self.world.sqs.sent), sent)

    def test_details_that_do_not_agree_go_to_finance(self):
        self.returns_file((self.pay, "example-main", 120000, "TM01"), (self.other, "example-zz", 4000, "TM01"))
        self.assertEqual((self.row(self.pay)["status"], self.row(self.pay)["checks"]), ("waiting", ["amount_differs"]))
        self.assertEqual(self.row(self.pay)["returned_amount"], 120000)
        self.assertEqual(self.row(self.other)["checks"], ["account_differs"])

    def test_a_return_after_the_window_goes_to_finance(self):
        late = inbound.bank_returns_text(dt.date(2027, 5, 3), "B0503-1", [
            {"ref": self.pay, "account_id": "example-main", "amount": 125000, "currency": "USD", "reason": "TM01",
             "returned_on": "2027-05-03"}])
        self.deliver("bank/returns/20270503-1.txt", late)
        self.assertEqual(self.row(self.pay)["checks"], ["outside_returns_window"])
        self.assertEqual(self.row(self.pay)["action"], "finance_review")

    def test_an_unknown_reference_is_kept_for_reconciliation_only(self):
        key = self.returns_file(("pay_99999999999999999999", "example-main", 500, "AC01"))
        self.assertIsNone(self.row("pay_99999999999999999999"))
        self.assertEqual(self.world.dynamodb.row("payout_recon", "pay_99999999999999999999")["status"], "unknown_reference")
        self.assertEqual(self.report(key)["returns"]["counts"], {"unknown_reference": 1})

    def test_a_payout_sent_again_and_returned_again_points_back(self):
        self.world.returned(self.pay, "mer-example", "example-main", 125000, status="resent",
                            resend_ref="rsd_00000000000000000001", resend_run="2027-04-19", resend_rail="bank",
                            resent_at="2027-04-19T06:03:00Z")
        self.returns_file(("rsd_00000000000000000001", "example-main", 125000, "AC04"), key="bank/returns/20270421-1.txt")
        row = self.row("rsd_00000000000000000001")
        self.assertEqual((row["payout_ref"], row["resend_of"], row["status"]), (self.pay, self.pay, "waiting"))
        self.assertIn("sent again as rsd_00000000000000000001", self.world.maintenance_requests()[0]["note"])

    def test_a_note_keeps_what_the_entry_already_said(self):
        entries = [e for e in self.world.dynamodb.rows("ledger_entries") if e["txn_ref"] == self.pay]
        for entry in entries:
            entry["note"] = "Merchant asked about this payout by phone."
            self.world.dynamodb.put("ledger_entries", entry)
        self.returns_file((self.pay, "example-main", 125000, "AC04"))
        for note in self.world.maintenance_requests():
            self.assertTrue(note["note"].startswith("Merchant asked about this payout by phone. | payout returned by bank"))

    def test_wallet_returns(self):
        text = inbound.wallet_returns_text(RETURNED, [{"ref": self.wallet, "account_id": "devshop-main", "amount": 2550,
                                                       "currency": "USD", "reason": "WALLET_RETRY",
                                                       "returned_on": RETURNED.isoformat()}])
        self.deliver("wallet/returns/2027-04-14.xml", text)
        self.assertEqual((self.row(self.wallet)["rail"], self.row(self.wallet)["status"]), ("platform_wallet", "ready"))

    def test_a_file_with_a_bad_trailer_is_not_used(self):
        text = inbound.bank_returns_text(RETURNED, "B1", [{"ref": self.pay, "account_id": "example-main", "amount": 125000,
                                                            "currency": "USD", "reason": "AC04", "returned_on": "2027-04-14"}])
        records = text.splitlines()
        records[-1] = "TR" + "1".rjust(8) + "1250.01".rjust(15) + records[-1][25:]
        self.deliver("bank/returns/20270414-9.txt", "\n".join(records) + "\n")
        self.assertIsNone(self.row(self.pay))
        self.assertFalse(self.report("bank/returns/20270414-9.txt")["used"])


class DecisionsTest(Base):
    def setUp(self):
        super().setUp()
        self.returns_file((self.pay, "example-main", 125000, "AC04"))

    def decide(self, action, team="finance-ops", reason="Merchant confirmed its new account on a call; checked."):
        return self.handler.lambda_handler({"action": action, "return_id": self.pay, "team": team, "reason": reason}, None)

    def test_finance_marks_a_return_ready(self):
        answer = self.decide("ready")
        self.assertEqual(answer["return"]["status"], "ready")
        self.assertEqual(answer["return"]["history"][-1]["by"], "finance-ops")
        self.assertEqual(self.decide("ready")["error"], "conflict")

    def test_other_teams_may_not(self):
        self.assertEqual(self.decide("ready", team="risk")["error"], "forbidden")
        self.assertEqual(self.row(self.pay)["status"], "waiting")

    def test_a_reason_is_required(self):
        self.assertEqual(self.decide("close", reason=" ")["error"], "invalid_request")

    def test_close(self):
        self.assertEqual(self.decide("close", reason="Paid by the merchant's other account, see the case.")["return"]["status"],
                         "closed")
        self.assertEqual(self.decide("ready")["error"], "conflict")


class AcknowledgementTest(Base):
    def ours(self):
        """The run's payment files as ll-payouts wrote them."""
        files = payout_fakes.payouts_handler().files
        bank = [{"account_id": "example-main", "txn_ref": self.pay, "amount": 125000, "currency": "USD", "rail": "bank"},
                {"account_id": "example-eu", "txn_ref": self.other, "amount": 4000, "currency": "USD", "rail": "bank"}]
        self.world.s3.put_object(Bucket="ll-payout-files", Key="runs/2027-04-12/bank.txt", Body=files.bank_file("2027-04-12", bank))
        return bank

    def ack(self, lines, run_id="2027-04-12"):
        key = f"bank/acks/{run_id}.txt"
        self.deliver(key, inbound.bank_ack_text(run_id, dt.datetime(2027, 4, 12, 9, 30), lines))
        return self.report(key)["acknowledgement"]

    def test_every_line_accepted(self):
        self.ours()
        result = self.ack([{"ref": self.pay, "account_id": "example-main", "amount": 125000, "currency": "USD", "status": "accepted"},
                           {"ref": self.other, "account_id": "example-eu", "amount": 4000, "currency": "USD", "status": "accepted"}])
        self.assertEqual(result["counts"], {"accepted": 2})
        self.assertEqual(result["exceptions"], {})
        self.assertEqual(self.world.dynamodb.row("payout_recon", self.pay)["run_id"], "2027-04-12")

    def test_a_rejected_line_is_a_return(self):
        self.ours()
        result = self.ack([{"ref": self.pay, "account_id": "example-main", "amount": 125000, "currency": "USD",
                            "status": "rejected", "reason": "AC01"},
                           {"ref": self.other, "account_id": "example-eu", "amount": 4000, "currency": "USD", "status": "accepted"}])
        self.assertEqual(result["exceptions"], {"rejected": [self.pay]})
        row = self.row(self.pay)
        self.assertEqual((row["kind"], row["reason"], row["returned_on"], row["status"]), ("rejection", "AC01", "2027-04-12", "waiting"))
        self.assertEqual(self.world.dynamodb.row("payout_recon", self.pay)["status"], "rejected")

    def test_differences_and_strangers_and_missing_lines(self):
        self.ours()
        result = self.ack([{"ref": self.pay, "account_id": "example-main", "amount": 125001, "currency": "USD", "status": "accepted"},
                           {"ref": "pay_77777777777777777777", "account_id": "example-main", "amount": 5, "currency": "USD",
                            "status": "accepted"}])
        self.assertEqual(result["exceptions"], {"amount_differs": [self.pay], "unknown_reference": ["pay_77777777777777777777"],
                                                "not_acknowledged": [self.other]})

    def test_a_late_acknowledgement_does_not_undo_a_return(self):
        self.ours()
        self.returns_file((self.pay, "example-main", 125000, "AC04"))
        result = self.ack([{"ref": self.pay, "account_id": "example-main", "amount": 125000, "currency": "USD", "status": "accepted"},
                           {"ref": self.other, "account_id": "example-eu", "amount": 4000, "currency": "USD", "status": "accepted"}])
        self.assertEqual(result["counts"], {"accepted": 1, "returned": 1})
        self.assertEqual(self.world.dynamodb.row("payout_recon", self.pay)["status"], "returned")

    def test_overdue(self):
        import recon
        payouts = [t for t in self.world.dynamodb.rows("transactions") if t["txn_type"] == "payout"]
        self.ack([{"ref": self.pay, "account_id": "example-main", "amount": 125000, "currency": "USD", "status": "accepted"}])
        late = recon.overdue(recon.all_rows(), payouts, dt.date(2027, 4, 14))
        self.assertEqual(sorted(r["txn_ref"] for r in late), sorted([self.other, self.wallet]))
        self.assertEqual(recon.overdue(recon.all_rows(), payouts, dt.date(2027, 4, 13)), [])


if __name__ == "__main__":
    unittest.main()
