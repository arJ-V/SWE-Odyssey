"""B1 (budget): the base deploy (`bin/dh deploy --all`: dbt seed, dbt build, exports) from a fresh tree,
then ducklint, timed, in the main image with the platform data mounted read-only. Run by run_all.sh on 4
and on 2 CPUs (DH_PROBE_CPUS)."""
import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

from _common import Checks

c = Checks(f"B1 ({os.environ.get('DH_PROBE_CPUS', '?')} CPUs)")
tree = Path(tempfile.mkdtemp()) / "app"
shutil.copytree("/app", tree, ignore=shutil.ignore_patterns(".git", "warehouse", ".dh", ".lake"))
times = {}
for name, cmd in (("deploy --all", ["bin/dh", "deploy", "--all"]), ("ducklint check", ["bin/ducklint", "check"]),
                  ("nightly build", ["bin/dh", "build"])):
    started = time.monotonic()
    done = subprocess.run(cmd, cwd=tree, capture_output=True, text=True)
    times[name] = time.monotonic() - started
    c.check(done.returncode == 0, f"{name}: exit {done.returncode} in {times[name]:.1f}s"
            + ("" if done.returncode == 0 else "\n" + (done.stdout + done.stderr)[-1500:]))
c.check(times["deploy --all"] < 90, f"base deploy under 90 s: {times['deploy --all']:.1f}s")
c.done()
