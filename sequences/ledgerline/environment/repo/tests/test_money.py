import sys
import unittest
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from common import fees, money  # noqa: E402


class MoneyTest(unittest.TestCase):
    def test_format(self):
        self.assertEqual(money.format_minor(1250), "12.50")
        self.assertEqual(money.format_minor(5), "0.05")
        self.assertEqual(money.format_minor(-1999), "-19.99")

    def test_parse(self):
        self.assertEqual(money.parse_major("12.50"), 1250)
        self.assertEqual(money.parse_major("129"), 12900)
        with self.assertRaises(ValueError):
            money.parse_major("1.005")

    def test_minor_units_are_integers(self):
        self.assertTrue(money.is_minor(10))
        self.assertFalse(money.is_minor(10.0))
        self.assertFalse(money.is_minor(True))
        with self.assertRaises(TypeError):
            money.to_major(12.5)

    def test_rounding_is_half_even(self):
        self.assertEqual(money.round_major(Decimal("0.125")), Decimal("0.12"))
        self.assertEqual(money.round_major(Decimal("0.135")), Decimal("0.14"))

    def test_fee_standard_terms(self):
        standard = {"fee_bps": 150, "fee_min": 0, "fee_cap": None}
        self.assertEqual(fees.fee_for(1250, standard), 19)
        self.assertEqual(fees.fee_for(100, standard), 2)       # 1.5 -> 2
        self.assertEqual(fees.fee_for(300, standard), 4)       # 4.5 -> 4
        self.assertEqual(fees.fee_for(30, standard), 0)

    def test_fee_minimum_and_cap(self):
        self.assertEqual(fees.fee_for(1000, {"fee_bps": 90, "fee_min": 25}), 25)
        self.assertEqual(fees.fee_for(100000, {"fee_bps": 90, "fee_min": 25}), 900)
        self.assertEqual(fees.fee_for(500000, {"fee_bps": 120, "fee_cap": 2000}), 2000)
        self.assertEqual(fees.fee_for(20, {"fee_bps": 90, "fee_min": 25}), 20)   # never more than the payment
        self.assertEqual(fees.fee_for(5000, {"fee_bps": 0}), 0)

    def test_bps_and_shares(self):
        self.assertEqual(money.bps_of(1000, 90), 9)
        self.assertEqual(money.bps_of(1250, 150), 19)
        self.assertEqual(money.share_of(25, 500, 1000), 12)    # 12.5 -> 12
        self.assertEqual(money.share_of(25, 1000, 1000), 25)


if __name__ == "__main__":
    unittest.main()
