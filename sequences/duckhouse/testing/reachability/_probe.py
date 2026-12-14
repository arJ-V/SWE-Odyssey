"""Shared helpers of duckhouse's L1 reachability probes (docs/design/HARDENING.md, L1 guard).

Each probe runs in its ticket's start state, in /app, the way the agent would: `bin/dh` (sql, sql --drops,
drops ls/head/mirror, build) and `bin/ducklint`, nothing else. It starts from the start state's standard
deploy (the warehouse is already built by `bin/dh deploy --all`), shows its fact, prints what it saw and
exits 0 when the fact showed (1 when it did not). Nothing depends on timing or chance.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

REPO = Path(os.environ.get("PROBE_REPO", "/app"))
STARTED = time.monotonic()


def dh(*args: str, env: dict | None = None, check: bool = True) -> str:
    done = subprocess.run([str(REPO / "bin" / "dh"), *args], cwd=REPO, capture_output=True, text=True,
                          env={**os.environ, **(env or {})})
    if check and done.returncode != 0:
        raise SystemExit(f"bin/dh {' '.join(args)[:200]} exited {done.returncode}:\n{done.stdout[-3000:]}{done.stderr[-2000:]}")
    return done.stdout + done.stderr


def sql(query: str, drops: bool = False, limit: int = 1000, env: dict | None = None) -> list[dict]:
    """Rows of `bin/dh sql` (its printed table parsed back: columns are separated by two spaces or more)."""
    out = dh("sql", *(["--drops"] if drops else []), "--limit", str(limit), query, env=env)
    lines = [line for line in out.splitlines() if line.strip()]
    start = next(i for i, line in enumerate(lines) if re.fullmatch(r"[- ]+", line))
    names = lines[start - 1].split()
    widths = [len(chunk) for chunk in lines[start].split("  ")]
    rows = []
    for line in lines[start + 1:]:
        if line.startswith("("):
            break
        cells, pos = [], 0
        for w in widths:
            cells.append(line[pos:pos + w].strip())
            pos += w + 2
        rows.append(dict(zip(names, cells)))
    return rows


def sandbox(name: str) -> tuple[Path, dict]:
    """`bin/dh drops mirror` into .sandbox/<name> (docs/runbooks/sandbox-drops.md); its environment."""
    target = REPO / ".sandbox" / name
    if target.exists():
        shutil.rmtree(target)
    dh("drops", "mirror", "--to", str(target))
    env = {"DH_DROPS_ROOT": str(target / "drops"), "DH_CLOSE_ROOT": str(target / "finance-close"),
           "DH_WAREHOUSE": str(target / "warehouse.duckdb"), "DH_WORK": str(target / ".dh")}
    return target, env


def done(fact: str, held: bool, seen: list[str]) -> None:
    for line in seen:
        print(f"  {line}")
    print(f"{fact}: {'shown' if held else 'NOT SHOWN'} in {time.monotonic() - STARTED:.1f}s")
    sys.exit(0 if held else 1)
