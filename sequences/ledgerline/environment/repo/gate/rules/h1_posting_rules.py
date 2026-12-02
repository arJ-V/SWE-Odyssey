"""H1: posting rules (docs/adr/0001-posting-rules.md).

- every rule in contracts/posting_rules.yaml is well formed: legs that name known roles and
  sides, with debit legs adding up to the credit legs, or an `amends` list for a maintenance rule
- every transaction type the code refers to has a rule
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import yaml

from gate import lib
from gate.engine import Finding

RULE = "H1-posting-rules"
REGISTRY = "contracts/posting_rules.yaml"
CORE_ATTRIBUTES = {"account_id", "seq", "entry_id", "txn_ref", "txn_type", "side", "amount", "posted_at"}
_TERM = re.compile(r"\s*([+-]?)\s*([A-Za-z_][A-Za-z0-9_]*)")


def _terms(expression: str) -> dict[str, int] | None:
    out: dict[str, int] = {}
    position, text = 0, str(expression).strip()
    while position < len(text):
        match = _TERM.match(text, position)
        if not match or (position > 0 and not match.group(1)):
            return None
        out[match.group(2)] = out.get(match.group(2), 0) + (-1 if match.group(1) == "-" else 1)
        position = match.end()
    return out or None


def _check_registry(registry: dict) -> list[Finding]:
    findings = []
    roles = registry.get("roles") or {}
    rules = registry.get("rules") or {}
    if not isinstance(roles, dict) or not isinstance(rules, dict) or not rules:
        return [Finding(RULE, REGISTRY, "must define roles and at least one rule")]
    for name, rule in rules.items():
        where = f"{REGISTRY}#{name}"
        if not isinstance(rule, dict) or not (rule.get("legs") or rule.get("amends")):
            findings.append(Finding(RULE, where, "rule has neither legs nor amends"))
            continue
        amends = rule.get("amends")
        if amends is not None:
            listed = [a for key in ("set", "remove") for a in ((amends or {}).get(key) or [])] if isinstance(amends, dict) else None
            if not listed:
                findings.append(Finding(RULE, where, "amends lists no attribute to set or remove"))
            else:
                for attribute in sorted(set(listed) & CORE_ATTRIBUTES):
                    findings.append(Finding(RULE, where, f"amends names the core entry attribute {attribute!r}"))
        legs = rule.get("legs")
        if legs is None:
            continue
        totals: dict[str, int] = {}
        broken = not isinstance(legs, list) or len(legs) < 2
        for leg in legs if isinstance(legs, list) else []:
            if not isinstance(leg, dict) or leg.get("role") not in roles or leg.get("side") not in ("debit", "credit"):
                findings.append(Finding(RULE, where, f"leg {leg!r} needs a known role and a side of debit or credit"))
                broken = True
                continue
            terms = _terms(leg.get("amount", ""))
            if terms is None:
                findings.append(Finding(RULE, where, f"cannot read amount expression {leg.get('amount')!r}"))
                broken = True
                continue
            sign = 1 if leg["side"] == "debit" else -1
            for term, factor in terms.items():
                totals[term] = totals.get(term, 0) + sign * factor
        if broken and not any(f.where == where for f in findings):
            findings.append(Finding(RULE, where, "a rule with legs needs at least two"))
        unbalanced = sorted(term for term, value in totals.items() if value)
        if unbalanced and not broken:
            findings.append(Finding(RULE, where, f"legs do not balance: debit and credit differ in {', '.join(unbalanced)}"))
    return findings


def _referenced_types(tree: ast.AST) -> list[tuple[int, str]]:
    found: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            name = lib.call_name(node)
            if name in ("posting_rules.legs", "posting_rules.rule", "ledger_write.amend") and node.args:
                literal = lib.constant_str(node.args[0])
                if literal is not None:
                    found.append((node.lineno, literal))
            for keyword in node.keywords:
                if keyword.arg == "txn_type" and lib.constant_str(keyword.value) is not None:
                    found.append((node.lineno, keyword.value.value))
        elif isinstance(node, ast.Compare):
            sides = [node.left, *node.comparators]
            if any(lib.mentions(side, ["txn_type"]) or "txn_type" in lib.identifiers(side) for side in sides):
                for side in sides:
                    if lib.constant_str(side) is not None:
                        found.append((node.lineno, side.value))
                    for literal in lib.string_elements(side) or []:
                        found.append((node.lineno, literal))
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            names = [t.id for t in targets if isinstance(t, ast.Name)]
            if node.value is not None and any(n.endswith("TXN_TYPES") or n.endswith("HANDLERS") for n in names):
                for literal in lib.string_elements(node.value) or []:
                    found.append((node.lineno, literal))
        elif isinstance(node, ast.Dict):
            for key, value in zip(node.keys, node.values):
                if key is not None and lib.constant_str(key) == "txn_type" and lib.constant_str(value) is not None:
                    found.append((node.lineno, value.value))
    return found


def check(repo: Path) -> list[Finding]:
    try:
        registry = yaml.safe_load((repo / REGISTRY).read_text()) or {}
    except (OSError, yaml.YAMLError) as exc:
        return [Finding(RULE, REGISTRY, f"cannot be read: {exc}")]
    findings = _check_registry(registry)
    known = set((registry.get("rules") or {}))
    for relative, tree in lib.python_files(repo):
        for line, txn_type in sorted(set(_referenced_types(tree))):
            if txn_type not in known:
                findings.append(Finding(RULE, f"{relative}:{line}",
                                        f"refers to transaction type {txn_type!r}, which has no posting rule"))
    return findings
