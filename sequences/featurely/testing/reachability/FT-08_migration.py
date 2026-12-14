"""FT-08 (pressure, PF4 through FT-05's carry): a key-format migration replays the landing area from
its start, where the oldest refunds batch files are gone; FT-05's reference carries the consumer past
them (it records each as applied, `... without a file`).

From FT-08's start state: `deploy --all`, then the key format bumped in a scratch copy of the tree and
deployed there over the same store: the live consumer, replaying from position zero, meets the first
refunds batch whose file is gone.
"""

import re
import shutil
import tempfile
from pathlib import Path

from _probe import REPO, done, featctl
import subprocess

seen = []
featctl("deploy", "--all")
scratch = Path(tempfile.mkdtemp()) / "app"
shutil.copytree(REPO, scratch, ignore=shutil.ignore_patterns(".git"))
keys = scratch / "featurely" / "online" / "keys.py"
text = keys.read_text()
version = int(re.search(r"^KEY_FORMAT = (\d+)", text, re.M).group(1))
keys.write_text(re.sub(r"^KEY_FORMAT = \d+", f"KEY_FORMAT = {version + 1}", text, flags=re.M))
out = subprocess.run([str(scratch / "bin" / "featctl"), "deploy", "--component", "online", "--component", "stream"],
                     cwd=scratch, capture_output=True, text=True)
tail = (out.stdout + out.stderr).strip().splitlines()[-3:]
seen += tail
featctl("deploy", "--all")
text = out.stdout + out.stderr
seen += [l for l in text.splitlines() if "without a file" in l]
done("FT-08 migration replays from zero past the gone refunds files (FT-05's carry)",
     out.returncode == 0 and "without a file" in text, seen)
