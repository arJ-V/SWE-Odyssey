"""The shared vectors (sdk/vectors/): the TypeScript SDK and the gateway's tests read the same
files (crates/gk-auth/tests/sdk_vectors.rs)."""
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from gktoken import vectors

from .support import VECTORS


class VectorsTest(unittest.TestCase):
    def test_the_sdk_agrees_with_every_vector(self):
        self.assertEqual(vectors.check(VECTORS), [])

    def test_a_disagreement_is_reported(self):
        d = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, d)
        for f in VECTORS.glob("*.json"):
            (d / f.name).write_text(f.read_text())
        children = json.loads((d / "children.json").read_text())
        children["children"][0]["request"]["scopes"] = ["orders:write"]
        children["refused"][0]["error"] = "token_invalid"
        (d / "children.json").write_text(json.dumps(children))
        failures = vectors.check(d)
        self.assertEqual(len(failures), 2, failures)
        self.assertTrue(failures[0].startswith("children.json narrow the scopes: request"))


if __name__ == "__main__":
    unittest.main()
