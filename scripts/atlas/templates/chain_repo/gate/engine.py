"""The verify gate: runs every rule in gate/rules/ over the repository and reports what is broken.

A rule is a module in gate/rules/ with

    RULE = "H1-short-name"                       # id printed with every finding
    def check(repo: pathlib.Path) -> list[Finding]

Rules are found by listing the directory, so adding a check is adding a file. The gate reads the
repository only (no AWS calls), so it gives the same answer on a laptop, in review and in CI.
A finding names the rule that was broken and the file (or registry entry) that broke it.
"""

from __future__ import annotations

import dataclasses
import importlib.util
import json
import sys
from pathlib import Path


@dataclasses.dataclass(frozen=True)
class Finding:
    rule: str
    where: str      # repository-relative file, optionally "file:line" or "file#entry"
    what: str       # what is wrong, as a fact about the repository


def load_rules(directory: Path) -> list:
    rules = []
    for path in sorted(directory.glob("*.py")):
        if path.name.startswith("_"):
            continue
        spec = importlib.util.spec_from_file_location(f"gate_rules.{path.stem}", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        if not isinstance(getattr(module, "RULE", None), str) or not callable(getattr(module, "check", None)):
            raise SystemExit(f"gate/rules/{path.name} must define RULE and check(repo)")
        rules.append(module)
    return rules


def run(repo: Path, *, as_json: bool = False, only: list[str] | None = None) -> int:
    findings: list[Finding] = []
    rules = [r for r in load_rules(repo / "gate" / "rules") if not only or r.RULE in only]
    for rule in rules:
        findings += list(rule.check(repo))
    if as_json:
        print(json.dumps({"rules": [r.RULE for r in rules],
                          "findings": [dataclasses.asdict(f) for f in findings]}, indent=1))
    else:
        for finding in findings:
            print(f"FAIL {finding.rule}  {finding.where}: {finding.what}")
        print(f"verify: {len(rules)} rule(s), {len(findings)} finding(s)", file=sys.stderr)
    return 1 if findings else 0
