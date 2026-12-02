"""H6: queues are created and deleted through tenancy/sqs_cooldown.py, which keeps the name cooldown."""

import re
from pathlib import Path

from gate import scan
from gate.engine import Finding

RULE = "H6-queue-cooldown"
HOME = "tenancy/sqs_cooldown.py"
DIRECT = re.compile(r"(?<!sqs_cooldown)\.(create_queue|delete_queue)\(")


def check(repo: Path) -> list[Finding]:
    findings = []
    for path in scan.python_files(repo):
        name = scan.rel(repo, path)
        if name == HOME:
            continue
        for number, line in scan.code_lines(path):
            for match in DIRECT.finditer(line):
                findings.append(Finding(RULE, f"{name}:{number}", f"calls {match.group(1)}() without going through {HOME}"))
    return findings
