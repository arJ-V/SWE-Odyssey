"""H4: a file's identity is the SHA-256 of its bytes (`sha256`); the storage ETag is never one.

The only code that may touch an ETag is the code that completes multipart uploads, where the
storage API asks for the ETag of each part.
"""

from __future__ import annotations

import re
from pathlib import Path

from gate.engine import Finding
from gate.rules import _scan

RULE = "H4-content-identity"
ETAG = re.compile(r"e[-_]?tag", re.IGNORECASE)
MULTIPART = ("services/presign/multipart.py", "services/presign/validation.py", "tools/upload.py")


def check(repo: Path) -> list[Finding]:
    findings: list[Finding] = []
    for path in _scan.python_files(repo):
        name = path.relative_to(repo).as_posix()
        if name in MULTIPART:
            continue
        try:
            lines = path.read_text().splitlines()
        except UnicodeDecodeError:
            continue
        for number, line in enumerate(lines, 1):
            if ETAG.search(line):
                findings.append(Finding(RULE, f"{name}:{number}", "uses the storage ETag"))
    return findings
