"""H2: the time comes from common/clock.py.

Whether a price is in force depends on what time it is, so every part of the system has to agree
on the time, and tests have to be able to move it. Code in services/ and common/ must not read
the wall clock itself (time.time, datetime.now, datetime.utcnow, date.today). The partner
sandbox is outside the rule: it stands in for systems that are not ours.
"""

import ast
from pathlib import Path

from gate.engine import Finding

RULE = "H2-system-clock"
SCOPE = ("services", "common")
EXEMPT_FILES = {"common/clock.py", "common/faults.py"}
EXEMPT_DIRS = ("services/partner_sandbox/",)
WALL_CLOCK = {("time", "time"), ("time", "time_ns"), ("datetime", "now"), ("datetime", "utcnow"), ("date", "today")}


def check(repo: Path) -> list[Finding]:
    findings = []
    for top in SCOPE:
        for path in sorted((repo / top).rglob("*.py")) if (repo / top).is_dir() else []:
            relative = path.relative_to(repo).as_posix()
            if relative in EXEMPT_FILES or relative.startswith(EXEMPT_DIRS) or "__pycache__" in path.parts:
                continue
            try:
                tree = ast.parse(path.read_text())
            except (SyntaxError, UnicodeDecodeError):
                continue
            for node in ast.walk(tree):
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                    owner = node.func.value
                    owner_name = owner.id if isinstance(owner, ast.Name) else owner.attr if isinstance(owner, ast.Attribute) else None
                    if (owner_name, node.func.attr) in WALL_CLOCK:
                        findings.append(Finding(RULE, f"{relative}:{node.lineno}",
                                                f"reads the wall clock with {owner_name}.{node.func.attr}()"))
    return findings
