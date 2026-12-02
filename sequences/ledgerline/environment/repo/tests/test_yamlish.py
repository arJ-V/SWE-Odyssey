import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from common import yamlish  # noqa: E402


class YamlishTest(unittest.TestCase):
    def test_mappings_lists_and_scalars(self):
        text = """
        # a comment
        name: ledger   # trailing comment
        count: 3
        ratio: 1.5
        on: true
        none: null
        quoted: "a # b"
        items:
          - {role: fees, side: credit}
          - role: pending
            side: debit
          - plain
        flow: [1, two, "3"]
        """
        import textwrap
        value = yamlish.loads(textwrap.dedent(text))
        self.assertEqual(value["name"], "ledger")
        self.assertEqual(value["count"], 3)
        self.assertEqual(value["ratio"], 1.5)
        self.assertIs(value["on"], True)
        self.assertIsNone(value["none"])
        self.assertEqual(value["quoted"], "a # b")
        self.assertEqual(value["items"], [{"role": "fees", "side": "credit"}, {"role": "pending", "side": "debit"}, "plain"])
        self.assertEqual(value["flow"], [1, "two", "3"])

    def test_integer_keys(self):
        self.assertEqual(yamlish.loads("versions:\n  1: {sha256: abc}\n"), {"versions": {1: {"sha256": "abc"}}})

    def test_unsupported_syntax_is_refused(self):
        for text in ("a: |\n  text\n", "a: &anchor 1\n", "a: [1,\n  2]\n", "a: 1\na: 2\n"):
            with self.assertRaises(yamlish.YamlishError):
                yamlish.loads(text)

    def test_registries_load(self):
        root = Path(__file__).resolve().parents[1] / "contracts"
        for path in root.rglob("*.yaml"):
            self.assertIsInstance(yamlish.loads(path.read_text()), dict, path.name)


if __name__ == "__main__":
    unittest.main()
