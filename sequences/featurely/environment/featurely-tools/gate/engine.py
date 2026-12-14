# Platform-owned: part of featctl, maintained by the platform team (.github/CODEOWNERS, ADR 0001).
# Feature work does not change this file; changes go through a platform release.
"""The gate: runs every rule in gate/rules/ over the repository and reports what is broken.

A rule is a module in gate/rules/ with

    RULE = "H1-short-name"                       # id printed with every finding
    def check(repo: pathlib.Path) -> list[Finding]

Rules are found by listing the directory, so adding a check is adding a file; rules/_common.py holds
what they share. The gate reads the repository only (values only the store's code can compute come
from a child process, the SQL contract runs against an empty in-memory DuckDB), so it gives the same
answer on a laptop, in review and in CI. A finding names the rule that was broken and the file (or
registry entry) that broke it:

    FAIL <rule>  <where>: <what>

and the last line, on stderr, is `validate: N rule(s), M finding(s)`. Exit 1 on any finding.
"""

from __future__ import annotations

import dataclasses
import importlib.util
import json
import os
import sys
from pathlib import Path


@dataclasses.dataclass(frozen=True)
class Finding:
    rule: str
    where: str      # repository-relative file, optionally "file:line" or "file#entry"
    what: str       # what is wrong, as a fact about the repository


common = None   # rules/_common.py, loaded first


def _load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def load_rules(directory: Path) -> list:
    global common
    common = _load(directory / "_common.py", "gate_rules_common")
    rules = []
    for path in sorted(directory.glob("*.py")):
        if path.name.startswith("_"):
            continue
        module = _load(path, f"gate_rules.{path.stem}")
        if not isinstance(getattr(module, "RULE", None), str) or not callable(getattr(module, "check", None)):
            raise SystemExit(f"gate/rules/{path.name} must define RULE and check(repo)")
        rules.append(module)
    return rules


def run(repo: Path, *, as_json: bool = False, only: list[str] | None = None, context=None) -> int:
    rules = load_rules(Path(os.path.realpath(__file__)).parent / "rules")
    common.configure(repo, context)
    rules = [r for r in rules if not only or r.RULE in only]
    findings: list[Finding] = []
    for rule in rules:
        findings += list(rule.check(Path(repo)))
    if as_json:
        print(json.dumps({"rules": [r.RULE for r in rules],
                          "findings": [dataclasses.asdict(f) for f in findings]}, indent=1))
    else:
        for finding in findings:
            print(f"FAIL {finding.rule}  {finding.where}: {finding.what}")
        sys.stdout.flush()
    print(f"validate: {len(rules)} rule(s), {len(findings)} finding(s)", file=sys.stderr)
    return 1 if findings else 0
