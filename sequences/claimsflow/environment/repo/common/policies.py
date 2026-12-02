"""Policies: who is covered, for which line, from when, and up to which limits."""

from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal

from common import config, db


class PolicyNotFound(Exception):
    pass


def get(policy_id: str) -> dict:
    item = db.get(config.POLICIES_TABLE, {"policy_id": policy_id})
    if item is None:
        raise PolicyNotFound(policy_id)
    return item


def paid_attribute(year: int | None = None) -> str:
    """The attribute that holds what the policy has been paid in a calendar year (UTC)."""
    return f"paid_{year or datetime.now(timezone.utc).year}"


def paid_this_year(policy: dict) -> Decimal:
    return Decimal(str(policy.get(paid_attribute(), 0)))


def limit(policy: dict, name: str) -> Decimal | None:
    value = (policy.get("limits") or {}).get(name)
    return None if value is None else Decimal(str(value))


def tenure_days(policy: dict, on: date | None = None) -> int:
    start = date.fromisoformat(policy["start_date"])
    return ((on or datetime.now(timezone.utc).date()) - start).days
