import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from common import accounts, posting_rules  # noqa: E402


class PostingRulesTest(unittest.TestCase):
    def test_terms(self):
        self.assertEqual(posting_rules.terms("gross - fee"), {"gross": 1, "fee": -1})
        self.assertEqual(posting_rules.terms("fee"), {"fee": 1})
        with self.assertRaises(posting_rules.RuleError):
            posting_rules.terms("gross -")

    def test_capture_legs_balance(self):
        legs = posting_rules.legs("capture", {"gross": 1250, "fee": 19})
        self.assertEqual([(leg["role"], leg["side"], leg["amount"]) for leg in legs], [
            ("processor_clearing", "debit", 1250), ("merchant_pending", "credit", 1231), ("platform_fees", "credit", 19)])

    def test_zero_leg_is_left_out(self):
        self.assertEqual(len(posting_rules.legs("capture", {"gross": 30, "fee": 0})), 2)

    def test_unknown_type(self):
        with self.assertRaises(posting_rules.RuleError):
            posting_rules.legs("chargeback", {"gross": 1})

    def test_ledger_accounts(self):
        self.assertEqual(accounts.ledger_account("kestrel-main", "merchant_pending"), "kestrel-main.pending")
        self.assertEqual(accounts.split("kestrel-main.fees"), ("kestrel-main", "fees"))
        self.assertEqual(accounts.role_of("kestrel-main.clearing"), "processor_clearing")


if __name__ == "__main__":
    unittest.main()
