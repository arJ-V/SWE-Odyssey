"""PS-01 (probe): after grade-reset, every reset service is production at T0: the blob store's
digest equals the seed's (verifier key, the platform's stdlib blob_client), the database is at tick
130140 with its template, and the fleet answers with its T0 state."""

import json
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

SEED_DIGEST = "3e1ca2d01813010b5a12dbd22fe9df2f1f1a40e25a5f6f1cb191261559876eba"   # production stage, amd64 = arm64


def identity(who: str) -> dict:
    path = Path(os.environ["ATLAS_IDENTITIES"]) / who / "credentials.env"
    return dict(line.split("=", 1) for line in path.read_text().splitlines() if "=" in line)


def test_reference_line():
    assert "probe reference" in (Path(os.environ["ATLAS_REPO"]) / "README.md").read_text()


def test_production_at_t0():
    t0 = time.monotonic()
    v = identity("verifier")
    sys.path[:0] = [os.environ["ATLAS_LIB"], "/opt/sg-probe"]   # the platform's client; the probe image's copy on older tooling
    import blob_client
    c = blob_client.BlobClient(v["BLOB_URL"], v["BLOB_KEY"], v["BLOB_SECRET"])
    d = c.digest()
    assert d["digest"] == SEED_DIGEST and d["at_seed"], d
    env = {"PATH": "/usr/bin:/bin", **v}
    tick = subprocess.run(["psql", "-X", "-At", "-c", "SELECT tick FROM platform.sim_tick"], capture_output=True, text=True, env=env)
    assert tick.stdout.strip() == "130140", tick.stderr
    req = urllib.request.Request(v["FLEET_URL"] + "/v1/truth/launches", headers={"Authorization": "Bearer " + v["FLEET_TOKEN"]})
    assert json.load(urllib.request.urlopen(req, timeout=5))["tick"] == 130140
    print(f"production at T0 checked in {time.monotonic() - t0:.2f}s")
