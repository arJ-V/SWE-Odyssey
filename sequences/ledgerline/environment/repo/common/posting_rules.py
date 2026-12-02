"""Posting rules (ADR-0001): what a transaction type does to the ledger.

contracts/posting_rules.yaml maps each transaction type to its legs. A leg names an account
role, a side and an amount expression over the amounts the caller supplies (for a capture:
`gross` and `fee`). The poster writes exactly what legs() returns; a transaction type without a
rule cannot be posted.
"""

from __future__ import annotations

import re

from common import registry

SIDES = ("debit", "credit")
_TOKEN = re.compile(r"\s*([A-Za-z_][A-Za-z0-9_]*|[+-])")


class RuleError(ValueError):
    pass


def rules() -> dict:
    return registry.load_yaml("posting_rules.yaml")["rules"]


def rule(txn_type: str) -> dict:
    try:
        return rules()[txn_type]
    except KeyError:
        raise RuleError(f"no posting rule for transaction type {txn_type!r}") from None


def terms(expression: str) -> dict[str, int]:
    """'gross - fee' -> {'gross': 1, 'fee': -1}."""
    out: dict[str, int] = {}
    sign, expect_name, position = 1, True, 0
    text = str(expression)
    while position < len(text.rstrip()):
        match = _TOKEN.match(text, position)
        if not match:
            raise RuleError(f"cannot read amount expression {expression!r}")
        token, position = match.group(1), match.end()
        if token in "+-":
            if expect_name and token == "-":
                sign = -sign
                continue
            if expect_name:
                continue
            sign, expect_name = (1 if token == "+" else -1), True
        else:
            if not expect_name:
                raise RuleError(f"cannot read amount expression {expression!r}")
            out[token] = out.get(token, 0) + sign
            sign, expect_name = 1, False
    if expect_name:
        raise RuleError(f"cannot read amount expression {expression!r}")
    return out


def evaluate(expression: str, amounts: dict[str, int]) -> int:
    total = 0
    for name, factor in terms(expression).items():
        if name not in amounts:
            raise RuleError(f"amount {name!r} is not available for expression {expression!r}")
        total += factor * amounts[name]
    return total


def legs(txn_type: str, amounts: dict[str, int]) -> list[dict]:
    """The legs of one transaction: [{'role', 'side', 'amount'}], zero-amount legs left out."""
    definition = rule(txn_type)
    if not definition.get("legs"):
        raise RuleError(f"posting rule {txn_type!r} has no legs")
    out = []
    for leg in definition["legs"]:
        amount = evaluate(leg["amount"], amounts)
        if amount < 0:
            raise RuleError(f"rule {txn_type!r}: leg {leg['role']} would post a negative amount ({amount})")
        if amount:
            out.append({"role": leg["role"], "side": leg["side"], "amount": amount})
    debit = sum(leg["amount"] for leg in out if leg["side"] == "debit")
    credit = sum(leg["amount"] for leg in out if leg["side"] == "credit")
    if debit != credit:
        raise RuleError(f"rule {txn_type!r} does not balance for {amounts}: debit {debit}, credit {credit}")
    return out
