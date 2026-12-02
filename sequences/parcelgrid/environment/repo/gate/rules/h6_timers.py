"""H6: nothing waits on a queue delay (docs/adr/0006-waiting.md)."""

from __future__ import annotations

import re
from pathlib import Path

from gate import source
from gate.engine import Finding

RULE = "H6-timers"
ROOTS = ("services", "common", "model", "projections", "deploy/components", "tools")
DELAY = re.compile(r"\bDelaySeconds\b|\bdelay_seconds\b", re.IGNORECASE)


def check(repo: Path) -> list[Finding]:
    findings = []
    for path in source.python_files(repo, *ROOTS):
        for number, line in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            if DELAY.search(line):
                findings.append(Finding(RULE, f"{source.rel(repo, path)}:{number}", "sets a queue delay"))
    return findings
