import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from common import pricing  # noqa: E402


def row(sk, amount):
    return {"sku": "SKU-1", "sk": sk, "region": sk.split("#")[0], "amount": amount, "effective_at": sk.split("#")[1]}


class PrecedenceTest(unittest.TestCase):
    def test_regional_row_wins_over_base(self):
        rows = [row("*#1717200000", 900), row("eu#1711000000", 1100)]
        self.assertEqual(pricing.current(rows, "eu")["amount"], 1100)
        self.assertEqual(pricing.current(rows, "us")["amount"], 900)

    def test_newest_row_of_the_scope(self):
        rows = [row("us#1717200000", 900), row("us#1727200000", 950), row("us#1707200000", 800)]
        self.assertEqual(pricing.current(rows, "us")["amount"], 950)

    def test_no_rows(self):
        self.assertIsNone(pricing.current([], "jp"))


if __name__ == "__main__":
    unittest.main()
