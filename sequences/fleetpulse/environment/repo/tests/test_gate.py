import unittest

from tests import helpers

helpers.service_path("query")
from gate import engine  # noqa: E402


class Gate(unittest.TestCase):
    def test_repository_passes_every_rule(self):
        findings = []
        for rule in engine.load_rules(helpers.REPO / "gate" / "rules"):
            findings += rule.check(helpers.REPO)
        self.assertEqual(findings, [])


if __name__ == "__main__":
    unittest.main()
