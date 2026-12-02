"""OPS-tools: operator tools are documented and do not write to the data stores themselves.

Every tools/<name>.py has a module docstring and is described in a runbook under docs/runbooks/.
A tool changes data by calling the API or a function that owns the data, never with its own
DynamoDB, S3, Kinesis or Firehose write (docs/adr/0006-operator-tools.md).
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

from gate.engine import Finding

RULE = "OPS-tools"
WRITES = re.compile(r"\.(put_item|update_item|delete_item|batch_write_item|transact_write_items|execute_statement|"
                    r"put_object|delete_object|delete_objects|copy_object|upload_file|upload_fileobj|"
                    r"put_record|put_records|put_record_batch)\(")


def check(repo: Path) -> list[Finding]:
    findings = []
    runbooks = "\n".join(p.read_text() for p in sorted((repo / "docs" / "runbooks").glob("*.md")))
    for path in sorted((repo / "tools").glob("*.py")):
        relative = path.relative_to(repo).as_posix()
        text = path.read_text()
        try:
            documented = ast.get_docstring(ast.parse(text))
        except SyntaxError:
            findings.append(Finding(RULE, relative, "cannot be parsed"))
            continue
        if not documented:
            findings.append(Finding(RULE, relative, "has no module docstring"))
        if relative not in runbooks:
            findings.append(Finding(RULE, relative, "is not described in any runbook under docs/runbooks/"))
        for number, line in enumerate(text.splitlines(), start=1):
            match = WRITES.search(line)
            if match:
                findings.append(Finding(RULE, f"{relative}:{number}", f"writes to a data store itself ({match.group(1)})"))
    return findings
