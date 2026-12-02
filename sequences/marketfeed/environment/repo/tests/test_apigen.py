import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from apigen import generate  # noqa: E402


class GenerateTest(unittest.TestCase):
    def test_generated_files_are_current(self):
        self.assertEqual(generate.stale(REPO), [])

    def test_gone_operations_are_mock_routes(self):
        gateway = generate.build({
            "info": {"version": "9"}, "x-mf-api": {"name": "A", "stage": "s", "function": "f"},
            "paths": {"/old": {"get": {"operationId": "old", "x-mf-gone": {"message": "moved"}}}}})
        self.assertEqual(gateway["routes"][0]["integration"]["status"], 410)
        self.assertIsNone(gateway["routes"][0]["handler"])


if __name__ == "__main__":
    unittest.main()
