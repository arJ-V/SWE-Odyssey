"""The rails' files as services/payout_returns/inbound.py reads them, and our own payment files read back."""

import datetime as dt
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import payout_fakes  # noqa: E402,F401
import files  # noqa: E402  (services/payouts/files.py)
import inbound  # noqa: E402

RECEIVED = dt.datetime(2027, 4, 12, 7, 15)
LINES = [
    {"ref": "pay_00000000000000000001", "account_id": "example-main", "amount": 125000, "currency": "USD"},
    {"ref": "pay_00000000000000000002", "account_id": "example-eu", "amount": 99, "currency": "USD"},
]


def parse(key: str, text: str):
    rail = "bank" if key.startswith("bank/") else "platform_wallet"
    return inbound.parse(key, text, rail, "bank/" if rail == "bank" else "wallet/")


class BankAcknowledgementTest(unittest.TestCase):
    def test_round_trip(self):
        lines = [dict(LINES[0], status="accepted"), dict(LINES[1], status="rejected", reason="AC04")]
        found = parse("bank/acks/2027-04-12.txt", inbound.bank_ack_text("2027-04-12", RECEIVED, lines))
        self.assertTrue(found.usable, found.problems)
        self.assertEqual(found.kind, "acks")
        self.assertEqual(found.header["run_id"], "2027-04-12")
        self.assertEqual(found.header["received_at"], "202704120715")
        self.assertEqual([(l["ref"], l["amount"], l["status"], l["reason"]) for l in found.lines],
                         [("pay_00000000000000000001", 125000, "accepted", None),
                          ("pay_00000000000000000002", 99, "rejected", "AC04")])

    def test_every_record_is_one_hundred_characters(self):
        text = inbound.bank_ack_text("2027-04-12", RECEIVED, [dict(LINES[0], status="accepted")])
        self.assertEqual({len(record) for record in text.splitlines()}, {100})

    def test_a_trailer_that_disagrees_makes_the_file_unusable(self):
        text = inbound.bank_ack_text("2027-04-12", RECEIVED, [dict(LINES[0], status="accepted")])
        records = text.splitlines()
        records[-1] = "TA" + "2".rjust(8) + records[-1][10:]
        found = parse("bank/acks/2027-04-12.txt", "\n".join(records) + "\n")
        self.assertFalse(found.usable)
        self.assertIn("trailer", found.problems[0]["problem"])

    def test_an_unknown_status_is_a_problem_of_its_line(self):
        text = inbound.bank_ack_text("2027-04-12", RECEIVED, [dict(LINES[0], status="accepted"),
                                                             dict(LINES[1], status="accepted")])
        records = text.splitlines()
        records[2] = records[2][:70] + "PEND" + records[2][74:]
        found = parse("bank/acks/2027-04-12.txt", "\n".join(records) + "\n")
        self.assertTrue(found.usable, "the other lines are still used")
        self.assertEqual([p["line"] for p in found.problems], [3])
        self.assertEqual(len(found.lines), 1)


class BankReturnsTest(unittest.TestCase):
    def test_round_trip(self):
        lines = [dict(LINES[0], reason="AC01", returned_on="2027-04-14", value_date="2027-04-12")]
        found = parse("bank/returns/20270414-1.txt", inbound.bank_returns_text(dt.date(2027, 4, 14), "B0414-1", lines))
        self.assertTrue(found.usable, found.problems)
        self.assertEqual(found.kind, "returns")
        self.assertEqual(found.header, {"file_date": "20270414", "file_id": "B0414-1"})
        line = found.lines[0]
        self.assertEqual((line["ref"], line["amount"], line["reason"], line["returned_on"]),
                         ("pay_00000000000000000001", 125000, "AC01", "2027-04-14"))

    def test_a_return_without_a_reason_is_not_used(self):
        lines = [dict(LINES[0], reason="", returned_on="2027-04-14")]
        found = parse("bank/returns/20270414-1.txt", inbound.bank_returns_text(dt.date(2027, 4, 14), "B1", lines))
        self.assertEqual(found.lines, [])
        self.assertEqual(found.problems[0]["line"], 2)

    def test_an_amount_finer_than_the_minor_unit_is_refused(self):
        text = inbound.bank_returns_text(dt.date(2027, 4, 14), "B1", [dict(LINES[0], reason="AC01", returned_on="2027-04-14")])
        records = text.splitlines()
        records[1] = records[1][:52] + "1250.001".rjust(15) + records[1][67:]
        found = parse("bank/returns/20270414-1.txt", "\n".join(records) + "\n")
        self.assertEqual(found.lines, [])
        self.assertIn("cannot be read", found.problems[0]["problem"])


class WalletTest(unittest.TestCase):
    def test_acknowledgement_round_trip(self):
        lines = [dict(LINES[0], status="accepted"), dict(LINES[1], status="rejected", reason="WALLET_CLOSED")]
        found = parse("wallet/acks/2027-04-12.xml", inbound.wallet_ack_text("2027-04-12", RECEIVED, lines))
        self.assertTrue(found.usable, found.problems)
        self.assertEqual(found.header["run_id"], "2027-04-12")
        self.assertEqual([(l["status"], l["reason"]) for l in found.lines], [("accepted", None), ("rejected", "WALLET_CLOSED")])



class OurPaymentFilesTest(unittest.TestCase):
    """services/payouts/files.py writes what inbound.py reads back: the formats agree."""

    REQUESTS = [dict(line, txn_ref=line["ref"], rail="bank") for line in LINES]

    def test_bank_file(self):
        text = files.bank_file("2027-04-12", self.REQUESTS)
        found = inbound.parse_payment_file("bank.txt", text)
        self.assertTrue(found.usable, found.problems)
        self.assertEqual([(l["ref"], l["account_id"], l["amount"]) for l in found.lines],
                         [(r["txn_ref"], r["account_id"], r["amount"]) for r in self.REQUESTS])
        self.assertEqual(found.header["run_id"], "2027-04-12")

    def test_wallet_file(self):
        text = files.wallet_file("2027-04-12", self.REQUESTS)
        found = inbound.parse_payment_file("wallet.xml", text)
        self.assertTrue(found.usable, found.problems)
        self.assertEqual([l["amount"] for l in found.lines], [125000, 99])


if __name__ == "__main__":
    unittest.main()
