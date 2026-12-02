"""H2: the claims table is written by common/claims.py and nothing else (docs/adr/0002-claim-states.md).

A file that names the claims table and calls a DynamoDB write is changing claims behind
transition(): no check against the state graph, no version check, no audit event.
"""

import re
from pathlib import Path

from gate.engine import Finding

RULE = "H2-claims-writes"
OWNER = "common/claims.py"
NAMES_TABLE = re.compile(r"""CLAIMS_TABLE|TableName["']?\s*[=:]\s*["']claims["']|Table\(\s*["']claims["']\s*\)|"""
                         r"""(?:INTO|UPDATE|FROM)\s+\\?["']?claims\b""", re.IGNORECASE)
WRITES = re.compile(r"\.(put_item|update_item|delete_item|batch_write_item|transact_write_items|"
                    r"execute_statement|batch_execute_statement|execute_transaction|batch_writer)\s*\(")


def check(repo: Path) -> list[Finding]:
    findings = []
    for directory in ("common", "services", "tools", "bin", "deploy", "workflow"):
        for path in sorted((repo / directory).rglob("*")):
            if not path.is_file() or path.suffix not in (".py", "") or "__pycache__" in path.parts:
                continue
            where = path.relative_to(repo).as_posix()
            if where in (OWNER, "common/config.py"):
                continue
            try:
                text = path.read_text()
            except UnicodeDecodeError:
                continue
            if NAMES_TABLE.search(text) and WRITES.search(text):
                findings.append(Finding(RULE, where, "writes to the claims table outside common/claims.py"))
    return findings
