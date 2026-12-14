"""The rules applied to the windows (contracts/risk_rules.yaml).

A rule is evaluated for a card at an hour in which the card paid: a `window` rule on that hour's
window, a `day` rule on the card's windows of the 24 hours ending with it; every condition of its
`when` must hold. A finding is the rule, the card, the hour and what was measured. Evaluating the
same hours again finds the same findings with the same ids; an id names the card by a digest of its
key (`card_ref`), so ids can be printed.
"""

from __future__ import annotations

import hashlib

import risk_contract
import risk_windows


def holds(rule: dict, measured: dict) -> tuple[bool, list[str]]:
    """(every condition holds, the conditions as they were met)."""
    when = rule.get("when") or {}
    met = []
    if "payments_at_least" in when:
        if measured["payments"] < int(when["payments_at_least"]):
            return False, []
        met.append(f"{measured['payments']} payments (at least {when['payments_at_least']})")
    if "merchants_at_least" in when:
        if len(measured["merchants"]) < int(when["merchants_at_least"]):
            return False, []
        met.append(f"{len(measured['merchants'])} merchants (at least {when['merchants_at_least']})")
    threshold = risk_contract.amount_threshold(rule)
    if threshold is not None:
        if measured["amount"] < threshold:
            return False, []
        met.append(f"amount at least {when['amount_at_least']} {risk_contract.contract().get('amount_currency', '')}".rstrip())
    return bool(met), met


def card_ref(subject: str) -> str:
    """A stable reference to a card that does not show it: the first 12 hex digits of the key's SHA-256."""
    return hashlib.sha256(subject.encode()).hexdigest()[:12]


def alert_id(rule_name: str, subject: str, hour: str) -> str:
    return f"{rule_name}:{card_ref(subject)}:{hour}"


def findings(windows: risk_windows.Windows, hours: list[str], only: list[str] | None = None) -> list[dict]:
    """Every rule that holds for any card at any of `hours`, oldest hour first."""
    rules = risk_contract.rules()
    if only:
        unknown = sorted(set(only) - set(rules))
        if unknown:
            raise ValueError(f"no rule {', '.join(unknown)}")
        rules = {name: rule for name, rule in rules.items() if name in only}
    out = []
    for hour in hours:
        for subject in windows.subjects():
            if windows.at(subject, hour) is None:
                continue
            for name, rule in sorted(rules.items()):
                measured = risk_windows.measure(windows.scope(subject, hour, rule["scope"]))
                ok, met = holds(rule, measured)
                if not ok:
                    continue
                out.append({"alert_id": alert_id(name, subject, hour), "rule": name, "severity": rule["severity"],
                            "description": rule.get("description", ""), "scope": rule["scope"], "subject": subject,
                            "window": hour, "met": met, "suppress_hours": int(rule.get("suppress_hours") or 0),
                            **measured})
    return out

