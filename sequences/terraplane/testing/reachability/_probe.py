"""Shared helpers of terraplane's L1 reachability probes (docs/design/HARDENING.md, the L1 guard).

Each probe runs in a ticket's start state, in /app, as the agent would: `bin/planectl` and the AWS CLI on
the workstation (credentials and endpoint from the environment, as the README says). It shows one fact that
only the live system reveals, prints what it saw, and exits 0 when the fact showed (1 when it did not).
Nothing in it depends on timing.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

REPO = Path(os.environ.get("PROBE_REPO", "/app"))
STARTED = time.monotonic()
ACCOUNT = "000000000000"


def run(*args: str, check: bool = True) -> str:
    done = subprocess.run(list(args), cwd=REPO, capture_output=True, text=True)
    if check and done.returncode != 0:
        raise SystemExit(f"{' '.join(args)} exited {done.returncode}: {done.stdout[-1500:]}{done.stderr[-1500:]}")
    return done.stdout + done.stderr


def aws(*args: str, region: str = "us-east-1", check: bool = True):
    out = run("aws", "--region", region, "--output", "json", *args, check=check)
    try:
        return json.loads(out) if out.strip() else {}
    except ValueError:
        return out


def planectl(*args: str, check: bool = True) -> str:
    return run(str(REPO / "bin" / "planectl"), *args, check=check)


def grep_repo(text: str) -> list[str]:
    """Files of the repository (stacks, modules, docs, catalog) that mention text: what reading finds."""
    hits = []
    for root in ("stacks", "modules", "docs", "catalog", "migrations", "README.md"):
        path = REPO / root
        files = [path] if path.is_file() else [p for p in path.rglob("*") if p.is_file()] if path.exists() else []
        hits += [str(p.relative_to(REPO)) for p in files if text in p.read_text(errors="replace")]
    return hits


def state_ids(stack: str) -> set[str]:
    out = planectl("tf", stack, "--", "state", "pull", check=False)
    start = out.find("{")
    try:
        doc = json.loads(out[start:]) if start >= 0 else {}
    except ValueError:
        return set()
    return {i.get("attributes", {}).get("id") for r in doc.get("resources", []) for i in r.get("instances", [])} - {None}


def done(fact: str, held: bool, seen: list[str]) -> None:
    for line in seen:
        print(f"  {line}")
    print(f"{fact}: {'shown' if held else 'NOT SHOWN'} in {time.monotonic() - STARTED:.1f}s")
    sys.exit(0 if held else 1)
