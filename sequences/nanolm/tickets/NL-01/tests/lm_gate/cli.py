"""lm-gate [--repo DIR]      check a tree; exit 1 on findings
lm-gate rules               list the rules"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from lm_gate import rules


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="lm-gate")
    p.add_argument("command", nargs="?", choices=["check", "rules"], default="check")
    p.add_argument("--repo", default=".")
    args = p.parse_args(argv)
    if args.command == "rules":
        for rule in rules.RULES:
            print(f"{rule.id:22s} {rule.what}")
        return 0
    repo = Path(args.repo).resolve()
    try:
        tree = rules.Tree(repo)
    except rules.ConfigError as exc:
        print(f"lm-gate: {exc}", file=sys.stderr)
        return 2
    findings = []
    for rule in rules.RULES:
        try:
            findings += [(rule.id, where, what) for where, what in rule.check(tree)]
        except Exception as exc:  # noqa: BLE001 - a rule that cannot run is a finding
            findings.append((rule.id, "-", f"rule could not run: {type(exc).__name__}: {exc}"))
    for rid, where, what in sorted(findings):
        print(f"FAIL {rid}  {where}: {what}")
    print(f"lm-gate: {len(rules.RULES)} rule(s), {len(findings)} finding(s)")
    return 1 if findings else 0
