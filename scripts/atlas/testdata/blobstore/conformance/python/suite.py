"""Named checks printed as JSON lines (the Go suite's format)."""

import json
import os
import sys
import time


class Suite:
    def __init__(self, client: str):
        self.client, self.total, self.failed = client, 0, 0

    def run(self, name, fn):
        started = time.monotonic()
        rec = {"client": self.client, "check": name}
        try:
            detail = fn()
            rec["ok"] = True
            if detail:
                rec["detail"] = str(detail)
        except Exception as exc:  # a failed check, recorded
            rec["ok"] = False
            rec["error"] = f"{type(exc).__name__}: {exc}"[:500]
            self.failed += 1
        self.total += 1
        rec["ms"] = int((time.monotonic() - started) * 1000)
        print(json.dumps(rec), flush=True)

    def done(self):
        print(json.dumps({"client": self.client, "summary": True, "checks": self.total, "failed": self.failed}))
        sys.exit(1 if self.failed else 0)


def env(name):
    value = os.environ.get(name)
    if not value:
        sys.exit(f"{name} is required")
    return value


def expect(cond, message):
    if not cond:
        raise AssertionError(message)
