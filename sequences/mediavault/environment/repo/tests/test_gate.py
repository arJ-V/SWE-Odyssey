import shutil
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from gate import engine  # noqa: E402


def findings(repo: Path) -> list:
    found = []
    for rule in engine.load_rules(REPO / "gate" / "rules"):
        found += rule.check(repo)
    return found


class Gate(unittest.TestCase):
    def setUp(self):
        self.copy = Path(tempfile.mkdtemp()) / "repo"
        shutil.copytree(REPO, self.copy, ignore=shutil.ignore_patterns(".git", "__pycache__"))

    def tearDown(self):
        shutil.rmtree(self.copy.parent, ignore_errors=True)

    def test_repository_is_clean(self):
        self.assertEqual(findings(REPO), [])

    def test_key_spelled_out_is_found(self):
        target = self.copy / "services" / "ops" / "rerender.py"
        target.write_text(target.read_text() + '\nBAD = "tenants/t-x/assets/a/original/f"\n')
        self.assertIn("H2-keys", {f.rule for f in findings(self.copy)})

    def test_write_outside_common_is_found(self):
        target = self.copy / "services" / "ops" / "rerender.py"
        target.write_text(target.read_text() + "\ndef bad(c):\n    c.put_item(TableName='assets', Item={})\n")
        self.assertIn("H3-transitions", {f.rule for f in findings(self.copy)})


if __name__ == "__main__":
    unittest.main()
