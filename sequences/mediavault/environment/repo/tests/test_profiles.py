import sys
import unittest
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from common import profiles  # noqa: E402


class Profiles(unittest.TestCase):
    def test_runtime_reader_agrees_with_yaml(self):
        for path in sorted((REPO / "profiles").glob("*.yaml")):
            if path.stem in profiles.RESERVED:
                continue
            self.assertEqual(profiles.parse(path.read_text()), yaml.safe_load(path.read_text()), path.name)

    def test_inline_values(self):
        document = profiles.parse("a: [x, y]\nb: {n: 3, s: 'q'}\nc: true\nd: \"1\"\n# note\n")
        self.assertEqual(document, {"a": ["x", "y"], "b": {"n": 3, "s": "q"}, "c": True, "d": "1"})

    def test_block_values_are_refused(self):
        with self.assertRaises(profiles.ProfileError):
            profiles.parse("a:\n  - x\n")

    def test_applicable_is_sorted_by_kind(self):
        kinds = [p["kind"] for p in profiles.applicable("video")]
        self.assertEqual(kinds, sorted(kinds))
        self.assertTrue(kinds)


if __name__ == "__main__":
    unittest.main()
