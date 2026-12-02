"""The bundled policy simulator: decides what an identity policy allows, offline.

evaluate() follows IAM's evaluation order for identity policies: an explicit Deny that matches
wins; otherwise a matching Allow allows; otherwise the request is implicitly denied. Actions match
case-insensitively, resources case-sensitively, and both understand `*` and `?`.

Statements with a Condition are not supported: has_conditions() lets callers refuse them.
"""

from __future__ import annotations

import re

ALLOW, DENY, IMPLICIT_DENY = "allow", "deny", "implicit_deny"


def _as_list(value) -> list:
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


def _match(pattern: str, value: str, ignore_case: bool) -> bool:
    regex = "".join(".*" if c == "*" else "." if c == "?" else re.escape(c) for c in pattern)
    return re.fullmatch(regex, value, re.IGNORECASE if ignore_case else 0) is not None


def _applies(statement: dict, action: str, resource: str) -> bool:
    if "NotAction" in statement:
        action_hit = not any(_match(p, action, True) for p in _as_list(statement["NotAction"]))
    else:
        action_hit = any(_match(p, action, True) for p in _as_list(statement.get("Action")))
    if "NotResource" in statement:
        resource_hit = not any(_match(p, resource, False) for p in _as_list(statement["NotResource"]))
    else:
        resource_hit = any(_match(p, resource, False) for p in _as_list(statement.get("Resource")))
    return action_hit and resource_hit


def statements(documents: list[dict]) -> list[dict]:
    return [s for document in documents for s in _as_list(document.get("Statement"))]


def has_conditions(documents: list[dict]) -> bool:
    return any("Condition" in s for s in statements(documents))


def evaluate(documents: list[dict], action: str, resource: str) -> str:
    """ALLOW, DENY (an explicit deny matched) or IMPLICIT_DENY (nothing allowed it)."""
    matching = [s for s in statements(documents) if _applies(s, action, resource)]
    if any(s.get("Effect") == "Deny" for s in matching):
        return DENY
    if any(s.get("Effect") == "Allow" for s in matching):
        return ALLOW
    return IMPLICIT_DENY


def allowed(documents: list[dict], action: str, resource: str) -> bool:
    return evaluate(documents, action, resource) == ALLOW
