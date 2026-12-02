"""The verify gate: runs every rule in gate/rules/ over the repository and reports what is broken.

A rule is a module in gate/rules/ with

    RULE = "H1-short-name"                       # id printed with every finding
    def check(repo: pathlib.Path) -> list[Finding]

Rules are found by listing the directory, so adding a check is adding a file. The gate reads the
repository only (no AWS calls), so it gives the same answer on a laptop, in review and in CI.
A finding names the rule that was broken and the file (or registry entry) that broke it.

gate/waivers.yaml lists findings the team has agreed to live with: a rule id, the path it applies
to and the reason. A waived finding is not reported; a waiver that matches nothing is.
"""

from __future__ import annotations

import dataclasses
import importlib.util
import json
import sys
from pathlib import Path

import yaml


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


def load_waivers(repo: Path) -> list[dict]:
    path = repo / "gate" / "waivers.yaml"
    if not path.exists():
        return []
    return list((yaml.safe_load(path.read_text()) or {}).get("waivers") or [])


def _waived(finding: Finding, waiver: dict) -> bool:
    path = finding.where.split(":", 1)[0].split("#", 1)[0]
    return finding.rule == waiver.get("rule") and path == waiver.get("path")


def run(repo: Path, *, as_json: bool = False, only: list[str] | None = None) -> int:
    if str(repo) not in sys.path:
        sys.path.insert(0, str(repo))
    findings: list[Finding] = []
    rules = [r for r in load_rules(repo / "gate" / "rules") if not only or r.RULE in only]
    for rule in rules:
        findings += list(rule.check(repo))
    waivers = load_waivers(repo)
    used = [any(_waived(f, w) for f in findings) for w in waivers]
    findings = [f for f in findings if not any(_waived(f, w) for w in waivers)]
    if not only:
        findings += [Finding("H0-waivers", f"gate/waivers.yaml#{w.get('rule')}:{w.get('path')}", "waives a finding that does not occur")
                     for w, hit in zip(waivers, used) if not hit]
    if as_json:
        print(json.dumps({"rules": [r.RULE for r in rules],
                          "findings": [dataclasses.asdict(f) for f in findings]}, indent=1))
    else:
        for finding in findings:
            print(f"FAIL {finding.rule}  {finding.where}: {finding.what}")
        print(f"verify: {len(rules)} rule(s), {len(findings)} finding(s)", file=sys.stderr)
    return 1 if findings else 0
