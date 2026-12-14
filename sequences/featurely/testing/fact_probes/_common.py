"""Shared helpers of the featurely platform fact probes (P1-P18; SEQUENCE.md, "Platform facts").

Two kinds of probe, run by run_all.sh in the sequence's own images:

- DuckDB and Python facts (P1-P8, P15-P18) run in the main image with no network
  (`docker run --network none`), as root or, where the fact says so, as `nobody`, with the store's
  interpreter (/opt/featurely-venv).
- Redis facts (P9-P14) run in the running probe stack's main container with the grader's identity
  exported (`devstack.py sh --verifier`, FEATURELY_REDIS_URL = the verifier's); the agent's own
  identity, `builder`, is read from /shared/agent/credentials.env, as the platform issued it.

Each probe prints what it observed and exits 0 when the fact holds, 1 when it does not.
"""

from __future__ import annotations

import os
import sys


class Checks:
    """Collects observations; exit status 0 when every check held."""

    def __init__(self, fact: str) -> None:
        self.fact, self.failed = fact, 0

    def check(self, ok: bool, what: str) -> bool:
        print(f"  {'ok  ' if ok else 'FAIL'} {what}", flush=True)
        self.failed += 0 if ok else 1
        return ok

    def note(self, what: str) -> None:
        print(f"  note {what}", flush=True)

    def done(self) -> None:
        print(f"{self.fact}: {'holds' if not self.failed else f'DOES NOT HOLD ({self.failed} check(s) failed)'}",
              flush=True)
        sys.exit(1 if self.failed else 0)


def identity_url(name: str) -> str:
    """The Redis URL of an identity: verifier (exported by devstack.py sh --verifier) or builder."""
    if name == "verifier":
        return os.environ["FEATURELY_REDIS_URL"]
    values = {}
    with open("/shared/agent/credentials.env", encoding="utf-8") as handle:
        for line in handle:
            if "=" in line:
                key, value = line.strip().split("=", 1)
                values[key] = value
    return values["FEATURELY_REDIS_URL"]


def redis_client(name: str, db: int = 0, **kwargs):
    import redis
    url = identity_url(name).rsplit("/", 1)[0] + f"/{db}"
    return redis.Redis.from_url(url, socket_timeout=10, **kwargs)


def error_of(call) -> str:
    """The error message of a call expected to fail ('' when it succeeded)."""
    try:
        call()
    except Exception as exc:  # noqa: BLE001 - any error is the observation
        return f"{type(exc).__name__}: {exc}"
    return ""
