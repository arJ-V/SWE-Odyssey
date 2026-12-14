"""Payout rails (contracts/payout_rails.yaml, docs/runbooks/payouts-rails.md).

A rail is how a payout leaves us. The merchant's terms name one (`payout_rail`); the registry says,
for each rail, which currencies it takes, which rail takes a payout it cannot, the days it moves
money and how long it takes to acknowledge a payment and to return one. ll-payouts asks route()
which rail a payout goes by; ll-payout-returns and the ledgerctl views ask the same module what a
rail's files look like and when its answers are due.

route() never invents a rail: one the registry does not list is passed through as the terms name it
(`ledgerctl payout-schedule check` lists such terms).
"""

from __future__ import annotations

import datetime as dt

from common import money, registry

REGISTRY = "payout_rails.yaml"
WEEKDAYS = ("MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN")
ACTIONS = ("resend", "merchant_action", "finance_review")

# Why a payout goes by another rail than the terms name, or by none.
ROUTED_AS_NAMED = None
CURRENCY_FALLBACK = "currency_fallback"
NOT_LISTED = "rail_not_listed"
NO_RAIL_TAKES_IT = "no_rail_takes_currency"


class RailError(ValueError):
    pass


def contract() -> dict:
    return registry.load_yaml(REGISTRY)


def rails() -> dict:
    return dict(contract()["rails"])


def names() -> list[str]:
    return sorted(rails())


def default_rail() -> str:
    return contract()["default_rail"]


def rail(name: str) -> dict:
    try:
        return dict(rails()[name])
    except KeyError:
        raise RailError(f"no payout rail {name!r} in contracts/{REGISTRY}") from None


def is_listed(name) -> bool:
    return isinstance(name, str) and name in rails()


def takes(name: str, currency: str) -> bool:
    """Whether the rail takes payouts in the currency."""
    accepted = rail(name).get("currencies")
    if accepted == "any":
        return True
    return currency in (accepted or [])


def route(requested: str | None, currency: str) -> tuple[str | None, str | None]:
    """(the rail the payout goes by, why it is not the one requested or None).

    `requested` is the merchant's `payout_rail` (None or empty: the default rail). A rail that does
    not take the currency hands the payout to its fallback, and so on; a chain that ends without a
    rail that takes it gives (None, NO_RAIL_TAKES_IT). A rail the registry does not list is returned
    as named, with NOT_LISTED.
    """
    name = requested or default_rail()
    if not is_listed(name):
        return name, NOT_LISTED
    seen = []
    current = name
    while current is not None:
        if current in seen:
            raise RailError(f"payout rail fallbacks loop: {' -> '.join(seen + [current])}")
        seen.append(current)
        if takes(current, currency):
            return current, (ROUTED_AS_NAMED if current == name else CURRENCY_FALLBACK)
        current = rail(current).get("fallback")
        if current is not None and not is_listed(current):
            raise RailError(f"payout rail {seen[-1]!r} falls back to {current!r}, which is not listed")
    return None, NO_RAIL_TAKES_IT


def payment_file(name: str) -> str:
    return rail(name)["payment_file"]


def payment_file_key(run_id: str, name: str) -> str:
    """Where ll-payouts writes the run's file for the rail (services/payouts/files.py)."""
    return f"runs/{run_id}/{payment_file(name)}"


# --- days ------------------------------------------------------------------------------------------

def weekday(day: dt.date) -> str:
    return WEEKDAYS[day.weekday()]


def is_processing_day(name: str, day: dt.date) -> bool:
    return weekday(day) in rail(name).get("processing_days", WEEKDAYS)


def next_processing_day(name: str, day: dt.date) -> dt.date:
    """The first processing day of the rail on or after `day`."""
    for offset in range(8):
        candidate = day + dt.timedelta(days=offset)
        if is_processing_day(name, candidate):
            return candidate
    raise RailError(f"payout rail {name!r} has no processing day")


def processing_days_after(name: str, day: dt.date, count: int) -> dt.date:
    """The `count`-th processing day of the rail after `day` (`day` itself is not counted)."""
    current = day
    for _ in range(max(count, 0)):
        current = next_processing_day(name, current + dt.timedelta(days=1))
    return current


def cutoff(name: str) -> dt.time:
    hours, minutes = (int(part) for part in str(rail(name).get("cutoff_utc", "23:59")).split(":"))
    return dt.time(hours, minutes)


def processed_on(name: str, sent_at: dt.datetime) -> dt.date:
    """The day the rail processes a file it received at `sent_at` (UTC): that day if it is a
    processing day and the file came before the cut-off, the next processing day otherwise."""
    day = sent_at.date()
    if is_processing_day(name, day) and sent_at.time() <= cutoff(name):
        return day
    return next_processing_day(name, day + dt.timedelta(days=1))


def acknowledgement_due(name: str, sent_at: dt.datetime) -> dt.date:
    """The last day on which the rail's acknowledgement of a file sent at `sent_at` is on time."""
    return processing_days_after(name, processed_on(name, sent_at), int(rail(name).get("acknowledgement_due_days", 1)))


def returns_window_ends(name: str, sent_on: dt.date) -> dt.date:
    return sent_on + dt.timedelta(days=int(rail(name).get("returns_window_days", 0)))


# --- what comes back ---------------------------------------------------------------------------------

def inbound_rail(key: str) -> str | None:
    """The rail whose inbound prefix the object key is under, or None."""
    for name, definition in rails().items():
        prefix = definition.get("inbound_prefix")
        if prefix and key.startswith(prefix):
            return name
    return None


def reasons() -> dict:
    return dict(contract().get("return_reasons") or {})


def reason(code: str) -> dict | None:
    found = reasons().get(code)
    return dict(found) if found else None


def action_for(code: str, rail_name: str | None = None) -> str:
    """What happens to a payout returned with the code: resend, merchant_action or finance_review.
    A code the registry does not know, or knows for another rail, is for finance to review."""
    found = reason(code)
    if not found or (rail_name and rail_name not in (found.get("rails") or [])):
        return "finance_review"
    action = found.get("action")
    return action if action in ACTIONS else "finance_review"


def meaning(code: str) -> str:
    found = reason(code)
    return found["meaning"] if found else "reason code not in the registry"


def teams_for(action: str) -> list[str]:
    """The console teams that may take an operator action on a return (`ready`, `close`)."""
    return list((contract().get("return_actions") or {}).get(action) or [])


# --- checks --------------------------------------------------------------------------------------------

def problems() -> list[str]:
    """What is wrong with the registry itself (tests/payouts, `ledgerctl payout-schedule check`)."""
    found = []
    every = rails()
    if default_rail() not in every:
        found.append(f"default_rail {default_rail()!r} is not a listed rail")
    known_currencies = set(money.currencies())
    for name, definition in sorted(every.items()):
        accepted = definition.get("currencies")
        if accepted != "any":
            if not isinstance(accepted, list) or not accepted:
                found.append(f"rail {name}: currencies must be `any` or a list")
            else:
                found += [f"rail {name}: currency {c} is not in contracts/currencies.yaml"
                          for c in accepted if c not in known_currencies]
        fallback = definition.get("fallback")
        if fallback is not None and fallback not in every:
            found.append(f"rail {name}: fallback {fallback!r} is not a listed rail")
        days = definition.get("processing_days") or []
        if not days or any(day not in WEEKDAYS for day in days):
            found.append(f"rail {name}: processing_days must name days among {', '.join(WEEKDAYS)}")
        for field in ("payment_file", "inbound_prefix"):
            if not definition.get(field):
                found.append(f"rail {name}: {field} is missing")
        try:
            cutoff(name)
        except ValueError:
            found.append(f"rail {name}: cutoff_utc must be HH:MM")
    prefixes = [d.get("inbound_prefix") for d in every.values() if d.get("inbound_prefix")]
    for one in prefixes:
        if any(other != one and other.startswith(one) for other in prefixes):
            found.append(f"inbound prefix {one!r} contains another rail's prefix")
    for code, definition in sorted(reasons().items()):
        if definition.get("action") not in ACTIONS:
            found.append(f"return reason {code}: action must be one of {', '.join(ACTIONS)}")
        for name in definition.get("rails") or []:
            if name not in every:
                found.append(f"return reason {code}: rail {name!r} is not listed")
    for action in ("ready", "close"):
        if not teams_for(action):
            found.append(f"return_actions.{action} names no team")
    return found
