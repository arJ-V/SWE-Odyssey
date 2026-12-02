import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from common import schema  # noqa: E402

REPO = Path(__file__).resolve().parents[1]


class SchemaTest(unittest.TestCase):
    def test_posting_request(self):
        document = json.loads((REPO / "contracts" / "posting_request.schema.json").read_text())
        request = {"txn_type": "capture", "txn_ref": "cap_1234", "merchant_id": "mer-kestrel", "account_id": "kestrel-main",
                   "client_ref": "ord-1", "amount": 1250, "payer_ref": "card_1", "accepted_at": "2026-01-14T09:30:00Z"}
        self.assertEqual(schema.validate(request, document), [])
        self.assertTrue(schema.validate(dict(request, amount=12.5), document))
        self.assertTrue(schema.validate(dict(request, accepted_at="yesterday"), document))
        self.assertTrue(schema.validate({k: v for k, v in request.items() if k != "client_ref"}, document))

    def test_keywords(self):
        document = {"type": "object", "required": ["a"], "additionalProperties": False,
                    "properties": {"a": {"type": "integer", "minimum": 1}, "b": {"enum": ["x", "y"]},
                                   "c": {"type": "array", "items": {"type": "string"}, "minItems": 1}}}
        self.assertEqual(schema.validate({"a": 1, "b": "x", "c": ["s"]}, document), [])
        self.assertEqual(len(schema.validate({"a": 0, "b": "z", "c": [], "d": 1}, document)), 4)
        self.assertTrue(schema.validate({"a": True}, document))


if __name__ == "__main__":
    unittest.main()
