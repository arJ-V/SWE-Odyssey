import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from common import money  # noqa: E402


class MoneyTest(unittest.TestCase):
    def test_to_minor(self):
        self.assertEqual(money.to_minor("19.99"), 1999)
        self.assertEqual(money.to_minor("7"), 700)
        self.assertEqual(money.to_minor("0.07"), 7)
        self.assertEqual(money.to_minor("1234.50"), 123450)

    def test_plain_decimals_only(self):
        for text in ("", "-1", "1e3", "1,50", " 2.00", "NaN", "0x10", ".5"):
            with self.assertRaises(ValueError):
                money.parse_decimal(text)

    def test_format(self):
        self.assertEqual(money.format_minor(1999), "19.99")
        self.assertEqual(money.format_minor(5), "0.05")


if __name__ == "__main__":
    unittest.main()
