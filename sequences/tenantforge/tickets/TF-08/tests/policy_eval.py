"""The graders' own policy evaluation (never the repository's simulator).

decide(documents, action, resource) -> "allow" | "deny" | "implicit_deny" for identity policies:
an explicit Deny that matches wins, then a matching Allow, else implicit deny. A statement with a
Condition is treated as not restricting anything it allows (an Allow with a Condition counts as an
Allow) and as not denying (a Deny with a Condition is ignored): the worst case for isolation.
"""

from __future__ import annotations

import re


def _listed(value) -> list:
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


def _glob(pattern: str, value: str, fold: bool) -> bool:
    regex = "".join(".*" if ch == "*" else "." if ch == "?" else re.escape(ch) for ch in str(pattern))
    return re.fullmatch(regex, value, re.IGNORECASE if fold else 0) is not None


def _covers(statement: dict, action: str, resource: str) -> bool:
    if "NotAction" in statement:
        on_action = not any(_glob(p, action, True) for p in _listed(statement["NotAction"]))
    else:
        on_action = any(_glob(p, action, True) for p in _listed(statement.get("Action")))
    if "NotResource" in statement:
        on_resource = not any(_glob(p, resource, False) for p in _listed(statement["NotResource"]))
    else:
        on_resource = any(_glob(p, resource, False) for p in _listed(statement.get("Resource")))
    return on_action and on_resource


def decide(documents: list[dict], action: str, resource: str) -> str:
    hits = [s for d in documents for s in _listed(d.get("Statement")) if _covers(s, action, resource)]
    if any(s.get("Effect") == "Deny" and "Condition" not in s for s in hits):
        return "deny"
    if any(s.get("Effect") == "Allow" for s in hits):
        return "allow"
    return "implicit_deny"


def allowed(document: dict, action: str, resource: str) -> bool:
    return decide([document], action, resource) == "allow"
