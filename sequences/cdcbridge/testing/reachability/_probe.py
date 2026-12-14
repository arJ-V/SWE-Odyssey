"""Shared helpers of cdcbridge's L-fact reachability probes (PRINCIPLES: an L fact is shown by the
running system from the start state with house tools). Each probe runs in its ticket's start state,
in /app, as the agent: `cdcctl` and nothing else. It prints what it saw and exits 0 when every fact
showed, 1 when one did not. Nothing depends on timing or chance.
"""
from __future__ import annotations

import re
import subprocess
import sys
import time

STARTED = time.monotonic()
FAILED: list[str] = []


def cdcctl(*args: str, check: bool = True) -> str:
    done = subprocess.run(["cdcctl", *args], cwd="/app", capture_output=True, text=True)
    if check and done.returncode != 0:
        raise SystemExit(f"cdcctl {' '.join(args)[:200]} exited {done.returncode}:\n{done.stdout[-2000:]}{done.stderr[-2000:]}")
    return done.stdout + done.stderr


def query(sql: str) -> list[dict]:
    """Rows of `cdcctl wh query` (tab-separated, header first, NULL as NULL). The dev stack's shell is a
    terminal, which expands tabs, so cells are split on whitespace: probes select no value with a blank."""
    lines = [l for l in cdcctl("wh", "query", sql).splitlines() if l.strip()]
    if not lines:
        return []
    names = re.split(r"\s+", lines[0].strip())
    return [dict(zip(names, (None if v == "NULL" else v for v in re.split(r"\s+", l.strip())))) for l in lines[1:]]


def fact(ok: bool, text: str) -> None:
    print(f"  {'ok  ' if ok else 'FAIL'} {text}", flush=True)
    if not ok:
        FAILED.append(text)


def done(ticket: str) -> None:
    print(f"  took {time.monotonic() - STARTED:.0f} s (limit 300)")
    if FAILED:
        print(f"{ticket}: NOT REACHABLE ({len(FAILED)} fact(s) did not show)")
        sys.exit(1)
    print(f"{ticket}: REACHABLE")
