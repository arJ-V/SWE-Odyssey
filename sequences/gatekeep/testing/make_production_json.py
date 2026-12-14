"""Write every ticket's tests/production.json: the graders' raw production credentials and ids
(docs/design/gatekeep/HARDENING-V2.md 3.1). Runs the same generator the image build runs
(environment/platform/production/build.py, seeded, so its output is the same) on the base
repository, in a scratch directory, and copies its facts.json. Run after any change to the
generator, the base migrations or the base policy bundles.

    python3 sequences/gatekeep/testing/make_production_json.py
"""
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

SEQ = Path(__file__).resolve().parent.parent
with tempfile.TemporaryDirectory() as tmp:
    subprocess.run([sys.executable, "-I", str(SEQ / "environment/platform/production/build.py"), "--repo", str(SEQ / "environment/repo"),
                    "--out", tmp], check=True)
    facts = Path(tmp) / "facts.json"
    for tests in sorted(SEQ.glob("tickets/*/tests")) + sorted(SEQ.glob("testing/base_probe/tickets/*/tests")):
        shutil.copyfile(facts, tests / "production.json")
        print("wrote", tests / "production.json")
