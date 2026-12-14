"""The risk rules contract (contracts/risk_rules.yaml) and its checks.

Two of its statements are about other code, so they are checked against that code: `signals.identity`
is a field of the counted event's current schema (contracts/events/), and ll-risk-feed's own
`signal_key()` (services/risk_feed/handler.py, packaged with this function) keys a detail carrying
that field as `<key_prefix><value>`. While either fails, the windows are keyed on something the rules
do not describe, and ll-risk-rules raises nothing (`signals_contract_broken`).
"""

from __future__ import annotations

from common import events, money, registry

CONTRACT = "risk_rules.yaml"
SCOPES = ("window", "day")
SEVERITIES = ("low", "medium", "high")
CONDITIONS = ("payments_at_least", "merchants_at_least", "amount_at_least")
HOURS_IN_DAY = 24


def contract() -> dict:
    return registry.load_yaml(CONTRACT)


def signals() -> dict:
    return dict(contract().get("signals") or {})


def rules() -> dict[str, dict]:
    return {name: dict(rule) for name, rule in (contract().get("rules") or {}).items()}


def scores() -> dict:
    return dict(contract().get("scores") or {})


def alert_teams() -> tuple[str, ...]:
    return tuple(contract().get("alert_teams") or ())


def key_prefix() -> str:
    return str(signals().get("key_prefix") or "")


def retention_days() -> int:
    return int(signals().get("retention_days") or 14)


def amount_threshold(rule: dict) -> int | None:
    """The rule's amount condition in minor units, or None when it has none."""
    text = (rule.get("when") or {}).get("amount_at_least")
    if text is None:
        return None
    return money.parse_major(str(text))


def _feed():
    """ll-risk-feed's handler, as packaged beside this function (or in the repository)."""
    from services.risk_feed import handler as risk_feed
    return risk_feed


def identity_problems() -> list[str]:
    """Does the counted event carry the identity, and does the feed key on it?"""
    spec = signals()
    event, identity, prefix = spec.get("event"), spec.get("identity"), spec.get("key_prefix")
    if not event or not identity or not prefix:
        return ["signals needs event, identity and key_prefix"]
    problems = []
    try:
        version = events.current_version(event)
        properties = (events.schema_for(event, version).get("properties") or {})
    except (events.EventRejected, registry.RegistryError) as exc:
        return [f"signals.event {event}: {exc}"]
    if identity not in properties:
        problems.append(f"signals.identity {identity!r} is not a field of {event} v{version} (fields: "
                        f"{', '.join(sorted(properties))})")
    probe = "probe-0000"
    try:
        keyed = _feed().signal_key({identity: probe})
    except Exception as exc:          # the feed's code is not ours to trust
        keyed = None
        problems.append(f"ll-risk-feed's signal_key() failed on a detail with {identity}: {exc!r}")
    else:
        if keyed != f"{prefix}{probe}":
            problems.append(f"ll-risk-feed does not key windows on {identity}: a detail carrying only {identity} "
                            f"is keyed {keyed!r}, not {prefix + probe!r}")
    return problems


def rule_problems() -> list[str]:
    problems = []
    found = rules()
    if not found:
        problems.append("no rules")
    for name, rule in sorted(found.items()):
        where = f"rules.{name}"
        if rule.get("scope") not in SCOPES:
            problems.append(f"{where}: scope must be one of {', '.join(SCOPES)}")
        if rule.get("severity") not in SEVERITIES:
            problems.append(f"{where}: severity must be one of {', '.join(SEVERITIES)}")
        when = rule.get("when") or {}
        unknown = sorted(set(when) - set(CONDITIONS))
        if not when or unknown:
            problems.append(f"{where}: when needs conditions among {', '.join(CONDITIONS)}"
                            + (f" (unknown: {', '.join(unknown)})" if unknown else ""))
        for condition in ("payments_at_least", "merchants_at_least"):
            value = when.get(condition)
            if value is not None and (not isinstance(value, int) or isinstance(value, bool) or value < 1):
                problems.append(f"{where}: {condition} must be a positive integer")
        try:
            threshold = amount_threshold(rule)
        except (ValueError, ArithmeticError) as exc:
            problems.append(f"{where}: amount_at_least {when.get('amount_at_least')!r}: {exc}")
        else:
            if threshold is not None and threshold <= 0:
                problems.append(f"{where}: amount_at_least must be positive")
        hours = rule.get("suppress_hours", 0)
        if not isinstance(hours, int) or isinstance(hours, bool) or hours < 0:
            problems.append(f"{where}: suppress_hours must be a whole number of hours")
    return problems


def score_problems() -> list[str]:
    spec = scores()
    problems = []
    if not isinstance(spec.get("lookback_days"), int) or spec["lookback_days"] < 1:
        problems.append("scores.lookback_days must be a positive integer")
    components = spec.get("components") or {}
    known = ("card_alerts", "dispute_rate", "refund_rate", "processor_exceptions", "risk_review")
    for name in components:
        if name not in known:
            problems.append(f"scores.components.{name}: ll-risk-rules does not compute it (known: {', '.join(known)})")
    for name, component in components.items():
        if not isinstance(component.get("cap"), int):
            problems.append(f"scores.components.{name}: cap must be an integer")
        for step in component.get("steps") or ():
            if not isinstance(step.get("at_least_bps"), int) or not isinstance(step.get("points"), int):
                problems.append(f"scores.components.{name}: every step needs at_least_bps and points (integers)")
    bands = spec.get("bands") or []
    if not bands or bands[-1].get("below") is not None:
        problems.append("scores.bands: the last band must have below: null")
    limits = [band.get("below") for band in bands[:-1]]
    if any(not isinstance(limit, int) for limit in limits) or limits != sorted(limits):
        problems.append("scores.bands: below must be integers in increasing order")
    return problems


def problems() -> list[str]:
    """Everything that stops the contract from being used; [] when it can be."""
    try:
        contract()
    except registry.RegistryError as exc:
        return [str(exc)]
    return identity_problems() + rule_problems() + score_problems()


def band_of(score: int) -> str:
    for band in scores().get("bands") or []:
        if band.get("below") is None or score < band["below"]:
            return band["band"]
    return "high"
