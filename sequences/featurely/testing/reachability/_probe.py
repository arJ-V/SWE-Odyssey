"""Shared helpers of the L1 reachability probes (docs/design/HARDENING.md, L1 guard).

Each probe runs in a ticket's start state, in /app, the way the agent would: `bin/featctl` commands,
the repository's tools, and queries through the store's own DuckDB connection
(featurely.offline.db.connect). It starts from `bin/featctl deploy --all`, shows its fact, prints
what it saw, and exits 0 when the fact showed (1 when it did not). Nothing in it depends on timing.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

REPO = Path(os.environ.get("PROBE_REPO", "/app"))
sys.path.insert(0, str(REPO))
STARTED = time.monotonic()


def featctl(*args: str, check: bool = True, env: dict | None = None) -> str:
    done = subprocess.run([str(REPO / "bin" / "featctl"), *args], cwd=REPO, capture_output=True, text=True,
                          env={**os.environ, **(env or {})})
    if check and done.returncode != 0:
        raise SystemExit(f"featctl {' '.join(args)} exited {done.returncode}: {done.stdout[-2000:]}{done.stderr[-2000:]}")
    return done.stdout + done.stderr


def tool(*args: str) -> str:
    done = subprocess.run([sys.executable, *args], cwd=REPO, capture_output=True, text=True)
    if done.returncode != 0:
        raise SystemExit(f"{' '.join(args)} exited {done.returncode}: {done.stdout[-2000:]}{done.stderr[-2000:]}")
    return done.stdout + done.stderr


def query(sql: str, params=None) -> list[tuple]:
    from featurely import config
    from featurely.offline import db
    con = db.connect(config.load(), read_only=True)
    try:
        return con.execute(sql, params or []).fetchall()
    finally:
        con.close()


def last_json(output: str) -> dict:
    return json.loads([line for line in output.splitlines() if line.startswith("{")][-1])


def done(fact: str, held: bool, seen: list[str]) -> None:
    for line in seen:
        print(f"  {line}")
    print(f"{fact}: {'shown' if held else 'NOT SHOWN'} in {time.monotonic() - STARTED:.1f}s")
    sys.exit(0 if held else 1)
