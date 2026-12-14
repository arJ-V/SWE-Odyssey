# Platform-owned: part of featctl, maintained by the platform team (.github/CODEOWNERS, ADR 0001).
# Feature work does not change this file; changes go through a platform release.
"""H2-consumer-refs (docs/consumers.md): registry/consumers.yaml lists each consumer's reads as pinned
refs of published versions, and the code and rule files under consumers/<name>/ name feature
versions only as literal "<name>@<k>" refs that this consumer declares."""

from __future__ import annotations

import re
from pathlib import Path

import gate_rules_common as common
from gate.engine import Finding

RULE = "H2-consumer-refs"
CONSUMERS = "registry/consumers.yaml"


def check(repo: Path) -> list[Finding]:
    findings = []
    specs, _ = common.registry(repo)
    data = common.registry_file(repo, "consumers.yaml")
    if data is None:
        return [Finding(RULE, CONSUMERS, "cannot be read")]
    consumers = data.get("consumers") or {}
    for name, spec in consumers.items():
        for ref in (spec or {}).get("reads") or []:
            target = specs.get(ref)
            if target is None or not target.locked:
                findings.append(Finding(RULE, f"{CONSUMERS}#{name}", f"reads {ref}, which is not a published version"))
    names = sorted({s.name for s in specs.values()}, key=len, reverse=True)
    if not names:
        return findings
    mention = re.compile(r"(?<![A-Za-z0-9_])(" + "|".join(map(re.escape, names)) + r")(@[0-9]+)?(?![A-Za-z0-9_])")
    for directory in sorted(p for p in (repo / "consumers").iterdir() if p.is_dir() and p.name != "__pycache__"):
        consumer = directory.name
        if consumer not in consumers:
            findings.append(Finding(RULE, f"consumers/{consumer}/", f"consumer {consumer} is not declared in {CONSUMERS}"))
            continue
        declared = set((consumers[consumer] or {}).get("reads") or [])
        for path in sorted(directory.rglob("*")):
            if not path.is_file() or "__pycache__" in path.parts:
                continue
            rel = common.rel(repo, path)
            text = path.read_text(encoding="utf-8", errors="replace")
            if path.suffix == ".py":
                lines = common.code_lines(text)
            elif path.suffix in (".yaml", ".yml"):
                lines = common.yaml_lines(text)
            else:
                lines = list(enumerate(text.splitlines(), start=1))
            for number, line in lines:
                for match in mention.finditer(line):
                    if not match.group(2):
                        findings.append(Finding(RULE, f"{rel}:{number}", f'ref "{match.group(1)}" has no version'))
                    elif match.group(0) not in declared:
                        findings.append(Finding(RULE, f"{rel}:{number}", f"ref {match.group(0)} is not declared for "
                                                                         f"{consumer} in {CONSUMERS}"))
    return findings
