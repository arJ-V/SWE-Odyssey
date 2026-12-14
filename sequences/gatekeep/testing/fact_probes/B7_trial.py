"""One grading run's build-side work at GK-08 scale, timed (B7): manifest check of /opt/gk-grader,
run homes, ancestor and configuration checks, the allowlisted copy, seed_cache of target-sut, the
build as gkbuild, c6check as gkgrader (all in gk_build.py grade), then the hand-over into a fresh
root-owned directory, the frozen fleet (here gk-devupstream from the image) as gkgrader and the
gateway as nobody, until /healthz answers. Prints one JSON line."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, "/tests/atlas")
import types  # noqa: E402


def _fail(msg):
    raise RuntimeError(msg)


sys.modules.setdefault("pytest", types.SimpleNamespace(fail=_fail))  # the trial's venv has pytest; this image does not
import compose_grader as cg  # noqa: E402

t0 = time.monotonic()
done = subprocess.run([sys.executable, "-I", "/opt/probe/gk_build.py", "grade", "--keep", *sys.argv[1:]],
                      capture_output=True, text=True)
grade = next(json.loads(l) for l in done.stdout.splitlines() if l.startswith('{"step"'))
times = dict(grade["times"])
t = time.monotonic()
built = Path(os.environ.get("ATLAS_RUN_HOMES", "/var/lib/odyssey-run-homes/step-3")) / "gkbuild/.seeded/target-sut/x86_64-unknown-linux-musl/debug/gatekeep"
handover = Path(tempfile.mkdtemp(prefix="gk-bin-", dir="/tmp"))
handover.chmod(0o755)
shutil.copyfile(built, handover / "gatekeep")
(handover / "gatekeep").chmod(0o755)
times["handover"] = round(time.monotonic() - t, 2)
t = time.monotonic()
os.environ["ATLAS_RUN_HOMES"] = "/var/lib/odyssey-run-homes/step-3"
fleet = cg.spawn("/var/cache/gatekeep/target/x86_64-unknown-linux-musl/debug/gk-devupstream", user="gkgrader",
                 identity=None, cwd=cg.private_dir("gkgrader"))
cg.wait_for_server("http://127.0.0.1:9004/t/x/admin/audit", timeout=30, status=503)
gw = cg.spawn(str(handover / "gatekeep"), identity=None,
              env={"GK_CLOCK": "manual", "GK_ADMIN_TOKEN": os.urandom(8).hex(), "GK_ROOT": "/opt/probe/start",
                   "GK_DATABASE_URL": "host=127.0.0.1 port=1 user=builder dbname=gatekeep connect_timeout=1"})
try:
    cg.wait_for_server("http://127.0.0.1:8080/healthz", timeout=60)
except RuntimeError:
    print(cg.log_tail(gw), file=sys.stderr)
    raise
times["start_fleet_and_gateway"] = round(time.monotonic() - t, 2)
cg.stop(gw)
cg.stop(fleet)
times["trial_total"] = round(time.monotonic() - t0, 1)
print(json.dumps({"build": grade["build"], "n_compiled": grade["n_compiled"], "times": times}))
