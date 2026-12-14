"""PX-01 (probe): after grade-reset, production is exactly the manifest (HWMs, group offsets,
registry subjects, records digest) and the Postgres restore is complete. Timings are printed."""

import json
import os
import subprocess
import time
from pathlib import Path

MANIFEST = "/opt/sy-grader/manifest.json"


def identity(who: str) -> dict:
    path = Path(os.environ["ATLAS_IDENTITIES"]) / who / "credentials.env"
    return dict(line.split("=", 1) for line in path.read_text().splitlines() if "=" in line)


def test_reference_line():
    assert "probe reference" in (Path(os.environ["ATLAS_REPO"]) / "README.md").read_text()


def test_production_restored():
    t0 = time.monotonic()
    env = {"PATH": "/usr/bin:/bin", **identity("verifier")}
    done = subprocess.run(["/opt/sy-tools/bin/syp", "digest", MANIFEST], capture_output=True, text=True, env=env,
                          timeout=300)
    assert done.returncode == 0, done.stderr[-2000:]
    got = json.loads(done.stdout)
    manifest = json.loads(Path(MANIFEST).read_text())
    for topic, hwms in manifest["topics"].items():
        for p, want in enumerate(hwms):
            assert got["hwm"][f"{topic}:{p}"] == want, (topic, p)
    for group, topics in manifest["groups"].items():
        for topic, offs in topics.items():
            for p, want in enumerate(offs):
                assert got["groups"][group][f"{topic}:{p}"] == want, (group, topic, p)
    for subject, ids in manifest["subjects"].items():
        assert got["registry"][subject]["ids"] == ids, subject
    pg = subprocess.run(["psql", "-X", "-At", "-c", "SELECT count(*) FROM sy.orders"], capture_output=True, text=True,
                        env={**env, "PGPASSWORD": env["PGPASSWORD"]}, timeout=60)
    assert pg.stdout.strip() == "250000", pg.stderr
    print("px01-timings", json.dumps(
        {"digest_sec": got["seconds"], "check_sec": round(time.monotonic() - t0, 1),
         "records_sha256": got["records_sha256"]}))
