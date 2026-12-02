import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from common import validation  # noqa: E402


class ValidationTest(unittest.TestCase):
    def test_sku(self):
        self.assertEqual(validation.sku("SKU-00042"), "SKU-00042")
        for bad in ("sku-1", "A", "SKU 1", None, ""):
            with self.assertRaises(validation.Invalid):
                validation.sku(bad)

    def test_scope_and_region(self):
        self.assertEqual(validation.scope("*"), "*")
        with self.assertRaises(validation.Invalid):
            validation.region("*")

    def test_schema(self):
        schema = {"type": "object", "required": ["a"], "additionalProperties": False,
                  "properties": {"a": {"type": "string", "pattern": "^[0-9]+$"}}}
        validation.check_schema(schema, {"a": "12"})
        for bad in ({}, {"a": "x"}, {"a": "1", "b": 2}, []):
            with self.assertRaises(validation.Invalid):
                validation.check_schema(schema, bad)


if __name__ == "__main__":
    unittest.main()
