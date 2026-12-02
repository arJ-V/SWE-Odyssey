"""Seed tenants and jobs (tools/seed_data/), created through the control API like any other tenant."""

import subprocess
import sys

import support

ORDER = 90


def deploy():
    done = subprocess.run([sys.executable, "-B", str(support.REPO / "tools" / "seed.py")], cwd=support.REPO)
    if done.returncode != 0:
        raise SystemExit("seeding failed")
