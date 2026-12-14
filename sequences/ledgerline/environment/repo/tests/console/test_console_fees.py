import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import console_fakes  # noqa: E402
from common import console_fees, fees  # noqa: E402

STANDARD = {"fee_bps": 150, "fee_min": 0, "fee_cap": None}


class PreviewTest(unittest.TestCase):
    def test_preview_is_what_the_poster_would_post(self):
        preview = console_fees.preview_capture(1250, STANDARD, "example-main")
        self.assertEqual((preview["fee"], preview["net"]), (fees.fee_for(1250, STANDARD), 1250 - 19))
        self.assertEqual([(leg["ledger_account"], leg["side"], leg["amount"]) for leg in preview["legs"]], [
            ("example-main.clearing", "debit", 1250), ("example-main.pending", "credit", 1231),
            ("example-main.fees", "credit", 19)])
        self.assertEqual(preview["effective_bps"], 152)

    def test_no_account_no_ledger_accounts(self):
        preview = console_fees.preview_capture(2500, STANDARD)
        self.assertEqual({leg["ledger_account"] for leg in preview["legs"]}, {None})

    def test_amounts_must_be_minor_units(self):
        for bad in (0, -5, 12.5, True):
            with self.assertRaises(console_fees.PreviewError):
                console_fees.preview_capture(bad, STANDARD)

    def test_compare_proposed_pricing(self):
        rows = console_fees.compare([1000, 100000, 500000], STANDARD, {"fee_bps": 120, "fee_cap": 2000})
        self.assertEqual([(r["fee_now"], r["fee_proposed"], r["difference"]) for r in rows],
                         [(15, 12, -3), (1500, 1200, -300), (7500, 2000, -5500)])

    def test_only_pricing_can_be_previewed(self):
        with self.assertRaises(console_fees.PreviewError):
            console_fees.proposed(STANDARD, {"dispute_fee": 0})
        with self.assertRaises(console_fees.PreviewError):
            console_fees.proposed(STANDARD, {"fee_bps": -1})
        self.assertIsNone(console_fees.proposed(dict(STANDARD, fee_cap=2000), {"fee_cap": None})["fee_cap"])

    def test_reprice_uses_recorded_fees_for_what_was_charged(self):
        captures = [{"txn_type": "capture", "amount": 10000, "fee": 90}, {"txn_type": "capture", "amount": 2000, "fee": 30}]
        out = console_fees.reprice(captures, STANDARD, {"fee_bps": 100})
        self.assertEqual(out, {"captures": 2, "charged": 120, "under_current_terms": 180, "under_proposed_terms": 120,
                               "difference": -60})

    def test_display_amounts(self):
        row = console_fees.format_row({"gross": 1250, "fee": 19, "net": 1231}, "USD")
        self.assertEqual((row["gross_display"], row["fee_display"], row["net_display"]), ("12.50", "0.19", "12.31"))


class ReadingTest(unittest.TestCase):
    def setUp(self):
        self.world = console_fakes.World()

    def tearDown(self):
        self.world.uninstall()

    def test_terms_are_read_fresh(self):
        self.world.terms("mer-example", fee_bps=90)
        self.assertEqual(console_fees.merchant_terms("mer-example")["fee_bps"], 90)
        self.world.terms("mer-example", fee_bps=80)
        self.assertEqual(console_fees.merchant_terms("mer-example")["fee_bps"], 80)
        with self.assertRaises(console_fees.PreviewError):
            console_fees.merchant_terms("mer-nobody")

    def test_recent_captures_are_captures_of_the_period(self):
        put = self.world.dynamodb.put
        for n, (txn_type, posted_at) in enumerate([("capture", "2028-02-01T10:00:00Z"), ("settlement", "2028-02-02T00:10:00Z"),
                                                   ("capture", "2028-02-20T10:00:00Z"), ("capture", "2028-03-05T10:00:00Z")]):
            put("transactions", {"txn_ref": f"t{n}", "txn_type": txn_type, "account_id": "example-main",
                                 "posted_at": posted_at, "amount": 1000, "fee": 15})
        found = console_fees.recent_captures("example-main", "2028-02-01", "2028-02-28")
        self.assertEqual([txn["txn_ref"] for txn in found], ["t0", "t2"])


if __name__ == "__main__":
    unittest.main()
