import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
GATE = os.environ.get("MV_GATE", "/opt/mediavault-tools/bin/mv-gate")


def findings(repo: Path) -> str:
    return subprocess.run([GATE, "check", "--repo", str(repo)], capture_output=True, text=True).stdout


@unittest.skipUnless(os.path.exists(GATE), "the gate is not installed (MV_GATE)")
class Gate(unittest.TestCase):
    def setUp(self):
        self.copy = Path(tempfile.mkdtemp()) / "repo"
        shutil.copytree(REPO, self.copy, ignore=shutil.ignore_patterns(".git", "__pycache__"))

    def tearDown(self):
        shutil.rmtree(self.copy.parent, ignore_errors=True)

    def test_repository_is_clean(self):
        self.assertEqual(findings(REPO), "")

    def test_key_spelled_out_is_found(self):
        target = self.copy / "services" / "ops" / "rerender.py"
        target.write_text(target.read_text() + '\nBAD = "tenants/t-x/assets/a/original/f"\n')
        self.assertIn("H2-keys", findings(self.copy))

    def test_write_outside_common_is_found(self):
        target = self.copy / "services" / "ops" / "rerender.py"
        target.write_text(target.read_text() + "\ndef bad(c):\n    c.put_item(TableName='assets', Item={})\n")
        self.assertIn("H3-transitions", findings(self.copy))


if __name__ == "__main__":
    unittest.main()
