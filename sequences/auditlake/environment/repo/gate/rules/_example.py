"""Example rule (files starting with "_" are not loaded). Copy, rename, and delete this file.

A rule states one house rule and finds every place the repository breaks it. Keep the message a
statement of fact ("publishes detail-type X, which has no schema in contracts/events/"): say which
rule and which file, not what to type to make it pass.
"""

from pathlib import Path

from gate.engine import Finding

RULE = "H0-example"


def check(repo: Path) -> list[Finding]:
    findings = []
    for path in sorted((repo / "services").rglob("*.py")):
        if "print(" in path.read_text():
            findings.append(Finding(RULE, path.relative_to(repo).as_posix(), "writes to stdout with print()"))
    return findings
