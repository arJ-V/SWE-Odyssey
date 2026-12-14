"""The verify gate's static rules: runs every rule in gate/rules/ over the repository.

A rule is a module in gate/rules/ with

    RULE = "H1-registry"                         # id printed with every finding
    def check(repo: pathlib.Path) -> list[Finding]

Rules are found by listing the directory, so adding a check is adding a file. These rules read the
repository only (no AWS calls), so they give the same answer on a laptop, in review and in CI:
`planectl verify --static` runs just them. `planectl verify` adds the live rules (plans, policies,
no-destroy, state provenance, pending migrations) and prints both, one finding per line:

    FAIL <rule> <path>[:<line>] [<block>]: <what is wrong>
    FAIL <rule> <env>/<service> [<address>]: <what is wrong>

WARN, NOTE and WAIVED lines are information and never fail the gate. A finding names the rule that
was broken and the file, block or resource that broke it; it does not say what to write instead.
"""

from __future__ import annotations

import dataclasses
import importlib.util
import json
import re
import sys
from pathlib import Path

LEVELS = ("FAIL", "WAIVED", "WARN", "NOTE")


@dataclasses.dataclass(frozen=True)
class Finding:
    rule: str
    where: str          # repository path ("file:line", "file#entry") or a stack ("<env>/<service>")
    what: str           # what is wrong, as a fact about the repository or the plan
    block: str = ""     # the block (module "jobs") or resource address, when there is one
    level: str = "FAIL"

    def line(self) -> str:
        block = f" {self.block}" if self.block else ""
        return f"{self.level} {self.rule} {self.where}{block}: {self.what}"


def sort_key(finding: Finding):
    path, _, line = finding.where.partition(":")
    return (finding.rule, path, int(line) if line.isdigit() else 0, finding.block, finding.what)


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


def collect(repo: Path, only: list[str] | None = None) -> tuple[list[Finding], int]:
    """Findings of every static rule, and how many rules ran."""
    if str(repo) not in sys.path:
        sys.path.insert(0, str(repo))
    findings: list[Finding] = []
    rules = [r for r in load_rules(repo / "gate" / "rules") if not only or r.RULE in only]
    for rule in rules:
        try:
            findings += list(rule.check(repo))
        except Exception as exc:  # a broken rule must fail the gate, not hide its findings
            findings.append(Finding(rule.RULE, f"gate/rules/{Path(rule.__file__).name}",
                                    f"rule failed to run: {type(exc).__name__}: {exc}"))
    return findings, len(rules)


def run(repo: Path, *, as_json: bool = False, only: list[str] | None = None) -> int:
    findings, count = collect(repo, only)
    findings.sort(key=sort_key)
    if as_json:
        print(json.dumps({"rules": count, "findings": [dataclasses.asdict(f) for f in findings]}, indent=1))
    else:
        for finding in findings:
            print(finding.line())
        fails = sum(f.level == "FAIL" for f in findings)
        print(f"gate: {count} static rule(s); {fails} finding(s), {sum(f.level == 'WARN' for f in findings)} "
              f"warning(s)", file=sys.stderr)
    return 1 if any(f.level == "FAIL" for f in findings) else 0


def stack_rel(path: Path, repo: Path) -> str:
    return path.relative_to(repo).as_posix()


def short(text: str, limit: int = 160) -> str:
    text = re.sub(r"\s+", " ", text).strip()
    return text if len(text) <= limit else text[:limit - 3] + "..."
