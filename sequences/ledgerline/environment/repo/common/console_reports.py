"""Reports over payout holds and merchant status for finance and risk (docs/runbooks/console-reports.md).

Two views, both read-only, both built from the same sources the payout run uses (common/holds.py
for holds, `merchants` for status, `balances` for money), so they say what the next payout run
will do:

- **Frozen merchants**: every merchant the payout run will not pay, and why: suspended (status),
  or held (one or more active payout holds, ADR-0011), with the money that is waiting.
- **Hold report**: the payout holds of a period, by team: placed, lifted, still active, how long
  they ran, and the active holds nobody has touched for STALE_DAYS.

The functions that compute the reports take plain rows, so they can be checked without AWS;
load() reads the rows.
"""

from __future__ import annotations

import datetime as dt

from common import console_lifecycle

AGE_BUCKETS = ((7, "0-7 days"), (30, "8-30 days"), (90, "31-90 days"), (None, "over 90 days"))
# An active hold that nobody has restated for this long is listed for its team to look at again.
STALE_DAYS = 30


def _day(timestamp: str) -> dt.date:
    return dt.date.fromisoformat(str(timestamp)[:10])


def age_bucket(days: int) -> str:
    for limit, label in AGE_BUCKETS:
        if limit is None or days <= limit:
            return label
    return AGE_BUCKETS[-1][1]


def is_active_on(hold: dict, day: dt.date) -> bool:
    """Whether the hold stopped payouts on `day`: placed on or before it and not lifted before it."""
    if _day(hold["placed_at"]) > day:
        return False
    if hold.get("active"):
        return True
    lifted = hold.get("lifted_at")
    return bool(lifted) and _day(lifted) > day


def days_held(hold: dict, as_of: dt.date) -> int:
    end = as_of if hold.get("active") or not hold.get("lifted_at") else _day(hold["lifted_at"])
    return (end - _day(hold["placed_at"])).days


def frozen(merchants: list[dict], holds: list[dict], money: dict[str, dict[str, int]], as_of: dt.date) -> list[dict]:
    """One row per merchant the payout run skips: `why` is `suspended`, `held` or both; `holds` the
    ids of its active holds with the teams that placed them; `waiting` the merchant's money by
    ledger account (from `money`: merchant id -> ledger account -> balance); `frozen_since` the
    earliest of its active holds' placement and its suspension."""
    active_by_merchant: dict[str, list[dict]] = {}
    for hold in holds:
        if hold.get("active"):
            active_by_merchant.setdefault(hold["merchant_id"], []).append(hold)
    rows = []
    for merchant in merchants:
        status = console_lifecycle.status_of(merchant)
        if status == console_lifecycle.CLOSED:
            continue
        mine = sorted(active_by_merchant.get(merchant["merchant_id"], []), key=lambda h: h["placed_at"])
        why = []
        if status != console_lifecycle.ACTIVE:
            why.append("suspended" if status == console_lifecycle.SUSPENDED else f"status {status or 'missing'}")
        if mine:
            why.append("held")
        if not why:
            continue
        starts = [h["placed_at"] for h in mine]
        if merchant.get("suspension"):
            starts.append(merchant["suspension"]["at"])
        since = min(starts) if starts else ""
        rows.append({
            "merchant_id": merchant["merchant_id"], "name": merchant.get("name", ""), "status": status,
            "why": why, "holds": [{"hold_id": h["hold_id"], "placed_by": h["placed_by"], "placed_at": h["placed_at"]}
                                   for h in mine],
            "teams": sorted({h["placed_by"] for h in mine} | ({merchant["suspension"]["by"]} if merchant.get("suspension") else set())),
            "frozen_since": since, "days": (as_of - _day(since)).days if since else None,
            "waiting": dict(sorted(money.get(merchant["merchant_id"], {}).items())),
        })
    return sorted(rows, key=lambda row: (row["frozen_since"], row["merchant_id"]))


def hold_report(holds: list[dict], since: dt.date, until: dt.date, as_of: dt.date) -> dict:
    """The holds of [since, until] by team, and the state of every active hold on `as_of`."""
    teams: dict[str, dict] = {}

    def team(name: str) -> dict:
        return teams.setdefault(name, {"placed": 0, "lifted": 0, "active": 0, "days_to_lift": []})

    active, stale = [], []
    for hold in holds:
        placed_on = _day(hold["placed_at"])
        if since <= placed_on <= until:
            team(hold["placed_by"])["placed"] += 1
        if not hold.get("active") and hold.get("lifted_at") and since <= _day(hold["lifted_at"]) <= until:
            row = team(hold["placed_by"])
            row["lifted"] += 1
            row["days_to_lift"].append(days_held(hold, as_of))
        if hold.get("active"):
            team(hold["placed_by"])["active"] += 1
            days = days_held(hold, as_of)
            active.append({"hold_id": hold["hold_id"], "merchant_id": hold["merchant_id"], "placed_by": hold["placed_by"],
                           "placed_at": hold["placed_at"], "days": days, "age": age_bucket(days)})
            untouched = (as_of - _day(hold.get("updated_at") or hold["placed_at"])).days
            if untouched >= STALE_DAYS:
                stale.append({"hold_id": hold["hold_id"], "merchant_id": hold["merchant_id"],
                              "placed_by": hold["placed_by"], "last_changed": hold.get("updated_at") or hold["placed_at"],
                              "untouched_days": untouched})
    by_team = {}
    for name, row in sorted(teams.items()):
        waits = sorted(row.pop("days_to_lift"))
        row["median_days_to_lift"] = _median(waits)
        row["longest_days_to_lift"] = waits[-1] if waits else None
        by_team[name] = row
    ages: dict[str, int] = {label: 0 for _, label in AGE_BUCKETS}
    for row in active:
        ages[row["age"]] += 1
    return {"since": since.isoformat(), "until": until.isoformat(), "as_of": as_of.isoformat(), "by_team": by_team,
            "active": sorted(active, key=lambda r: (-r["days"], r["hold_id"])), "active_by_age": ages,
            "stale": sorted(stale, key=lambda r: (-r["untouched_days"], r["hold_id"]))}


def _median(values: list[int]):
    """The median of whole days, as a whole day (the lower middle of an even count)."""
    if not values:
        return None
    return values[(len(values) - 1) // 2]


def held_on(holds: list[dict], day: dt.date) -> dict[str, list[str]]:
    """merchant id -> ids of the holds that stopped its payouts on `day` (for questions like "why was
    this merchant not paid on Monday")."""
    out: dict[str, list[str]] = {}
    for hold in holds:
        if is_active_on(hold, day):
            out.setdefault(hold["merchant_id"], []).append(hold["hold_id"])
    return {merchant: sorted(ids) for merchant, ids in sorted(out.items())}


# --- reading -------------------------------------------------------------------------------------

def load(*, with_money: bool = True) -> tuple[list[dict], list[dict], dict[str, dict[str, int]]]:
    """(merchants, every hold, money of the merchants the payout run skips) from the live tables."""
    from common import holds, merchants
    all_merchants = merchants.all_merchants()
    all_holds = holds.all_holds()
    money: dict[str, dict[str, int]] = {}
    if with_money:
        held = {h["merchant_id"] for h in all_holds if h.get("active")}
        for merchant in all_merchants:
            skipped = merchant["merchant_id"] in held or not console_lifecycle.is_payable(merchant)
            if skipped and console_lifecycle.status_of(merchant) != console_lifecycle.CLOSED:
                money[merchant["merchant_id"]] = {name: amount for name, amount in
                                                  console_lifecycle.merchant_money(merchant).items() if amount}
    return all_merchants, all_holds, money
