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

    def test_fee(self):
        self.assertEqual(fees.fee_for(1250), 19)
        self.assertEqual(fees.fee_for(100), 2)       # 1.5 -> 2
        self.assertEqual(fees.fee_for(300), 4)       # 4.5 -> 4
        self.assertEqual(fees.fee_for(30), 0)


if __name__ == "__main__":
    unittest.main()
