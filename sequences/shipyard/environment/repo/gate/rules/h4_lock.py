"""H4: the deploy lock is taken and given back in one place, and what is live changes only in the pipeline."""

import re
from pathlib import Path

from gate.engine import Finding

RULE = "H4-lock-discipline"
LOCK_HOME = "pipeline/lock.py"
ALIAS_HOME = "common/lambda_ops.py"
ALIAS_CALL = re.compile(r"\.(create_alias|update_alias|delete_alias)\(")
ALIAS_HELPER = re.compile(r"\b(set_alias|set_alias_weights)\(")
MAY_SHIFT = ("pipeline/", "tools/seed.py", ALIAS_HOME)
SKIP = ("gate/", "docs/")


def check(repo: Path) -> list[Finding]:
    findings = []
    for path in sorted(repo.rglob("*.py")):
        relative = path.relative_to(repo).as_posix()
        if relative.startswith(SKIP) or "__pycache__" in relative:
            continue
        text = path.read_text()
        if relative != LOCK_HOME and re.search(r"\blocks_table\b", text):
            findings.append(Finding(RULE, relative, "uses the locks table outside pipeline/lock.py"))
        if relative != ALIAS_HOME:
            for call in sorted(set(ALIAS_CALL.findall(text))):
                findings.append(Finding(RULE, relative, f"calls {call} directly instead of through common/lambda_ops.py"))
        if not relative.startswith(MAY_SHIFT) and ALIAS_HELPER.search(text):
            findings.append(Finding(RULE, relative, "moves an alias outside the pipeline"))
    return findings
