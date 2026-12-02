"""H2: per-tenant names are built in tenancy/names.py and nowhere else."""

import re
from pathlib import Path

from gate import scan
from gate.engine import Finding

RULE = "H2-names"
HOME = "tenancy/names.py"
# Shapes of per-tenant names, as they would appear in a string literal ({} is an f-string hole).
SHAPES = (
    (re.compile(r"(^|[^a-z0-9])t-(\{\}|%s|$)"), "a t-<id>-... resource name"),
    (re.compile(r"(^|[^a-z0-9])tf-(\{\}|%s)"), "a tf-<id>-... resource name"),
    (re.compile(r"/tf/tenants/"), "a tenant parameter path"),
    (re.compile(r"(^|[^a-z0-9/])tf/(\{\}|%s|$)"), "a tenant secret name"),
    (re.compile(r"alias/tf-"), "a tenant key alias"),
    (re.compile(r"TENANT#"), "a tenant data key"),
)


def check(repo: Path) -> list[Finding]:
    findings = []
    for path in scan.python_files(repo):
        name = scan.rel(repo, path)
        if name == HOME:
            continue
        for number, text in scan.string_literals(path):
            for shape, what in SHAPES:
                if shape.search(text):
                    findings.append(Finding(RULE, f"{name}:{number}", f"builds {what} outside {HOME}"))
                    break
    return findings
