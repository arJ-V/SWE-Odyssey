"""Account rows from profile values (ADR 0012): how a reader that presents accounts adds up the
profiles on a plan.

    plans = entities.load(cfg).accounts(profiles)                 # {owner: [member profiles]}
    rows = entities.fold(values, plans, {"customer_sessions_30d@1": "sum",
                                         "customer_avg_basket_30d@1": "owner"})
    -> {owner: {ref: value}}, one row per account, in the order of `plans`

`values` is what the reader got from the SDK, {profile: {ref: value}}, filled or not; the fold takes
them as they are. A reader that must reproduce the nightly export's numbers folds what the SDK filled
by each version's policy, as the export did (ADR 0004: consumers never fill values themselves).

Each ref needs a rule, named by the reader; there is no default, because no rule is right for every
feature, and a wrong one is silent:

    sum     the owner's value plus every member's: counts and money. A missing value adds nothing;
            the account's value is missing only when every profile's is
    owner   the owner's own value, the members' ignored: averages, ratios, anything that does not add
            up across people
    max     the largest of the profiles' values
    min     the smallest, e.g. the days since the account's most recent order
    any     true when any profile's value is true: flags ("someone on the plan opened a ticket")

An account whose owner has no values of its own (only its members are served) has the owner's
values missing: `owner` gives None, the other rules fold the members'.
"""

from __future__ import annotations

from featurely.errors import UsageError

RULES = ("sum", "owner", "max", "min", "any")


def _present(items):
    return [v for v in items if v is not None]


def _fold_one(rule: str, own, members: list):
    if rule == "owner":
        return own
    present = _present([own, *members])
    if not present:
        return None
    if rule == "sum":
        return sum(present)
    if rule == "max":
        return max(present)
    if rule == "min":
        return min(present)
    return any(bool(v) for v in present)


def check_rules(rules: dict[str, str]) -> dict[str, str]:
    unknown = {ref: rule for ref, rule in rules.items() if rule not in RULES}
    if unknown:
        raise UsageError(f"unknown fold rule(s) {unknown}; rules: {', '.join(RULES)}")
    return rules


def fold(values: dict[str, dict[str, object]], plans: dict[str, list[str]],
         rules: dict[str, str]) -> dict[str, dict[str, object]]:
    """One row per account of `plans`: each ref of `rules` folded by its rule over the owner's value
    and the values of the member profiles on the plan."""
    check_rules(rules)
    out: dict[str, dict[str, object]] = {}
    for owner, members in plans.items():
        own = values.get(owner) or {}
        row = {}
        for ref, rule in rules.items():
            missing = [m for m in members if m not in values]
            if missing:
                raise UsageError(f"no values for {missing[:3]} on {owner}'s plan: read every profile of the plans")
            row[ref] = _fold_one(rule, own.get(ref), [values[m].get(ref) for m in members])
        out[owner] = row
    return out
