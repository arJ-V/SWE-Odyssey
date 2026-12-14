"""Payout schedules (contracts/payout_rails.yaml `schedules`, docs/runbooks/payouts-schedules.md).

A merchant's terms say how often it is paid (`payout_schedule`: weekly or daily). Two EventBridge
rules start ll-payouts on schedule, each with the schedule's name as the event:

    ll-payouts-weekly   Mondays 06:00 UTC          {"schedule": "weekly"}
    ll-payouts-daily    Tuesday to Friday 06:00    {"schedule": "daily"}

A scheduled run of day D pays every merchant whose schedule has D's weekday among its `run_days`:
the Monday run pays the weekly merchants and the daily ones, the other runs only the daily ones.
Its run id comes from the schedule that started it and the day (`2026-04-13`, `daily-2026-04-14`),
never from the clock of the attempt, so a run that is started again for the same day (a retried
invocation, an operator catching up with {"schedule": "weekly", "date": "2026-04-13"}) asks for the
same payouts again under the same client references and pays nothing twice.

A run asked for by name ({"run_id": ..., "merchants": [...]}, `ledgerctl payouts run`) is not a
scheduled run: it pays the merchants listed, or every merchant, whatever their schedule.
"""

from __future__ import annotations

import datetime as dt

import rails
from common import registry

UNKNOWN = "unknown_schedule"

# The days each schedule rule starts a run (deploy/components/payouts.py; the two never start on the
# same day). A schedule in the registry with run days no rule starts on is paid only by those rules'
# runs: the Monday run pays every merchant due on Mondays, whatever its schedule.
RULE_DAYS = {"weekly": ("MON",), "daily": ("TUE", "WED", "THU", "FRI")}


class ScheduleError(ValueError):
    pass


def schedules() -> dict:
    return dict(registry.load_yaml(rails.REGISTRY)["schedules"])


def default_schedule() -> str:
    return registry.load_yaml(rails.REGISTRY)["default_schedule"]


def schedule_of(merchant_terms: dict | None) -> tuple[str, str | None]:
    """(the schedule the merchant is paid on, a problem or None). Terms without `payout_schedule`
    are on the default schedule; a value the registry does not list is read as the default
    schedule too, and reported, so that a typo in the terms never stops a merchant's payouts."""
    named = (merchant_terms or {}).get("payout_schedule")
    if named in (None, ""):
        return default_schedule(), None
    if isinstance(named, str) and named in schedules():
        return named, None
    return default_schedule(), UNKNOWN


def run_days(name: str) -> list[str]:
    try:
        return list(schedules()[name]["run_days"])
    except KeyError:
        raise ScheduleError(f"no payout schedule {name!r}") from None


def is_due(name: str, day: dt.date) -> bool:
    """Whether a merchant on the schedule is paid by the scheduled run of `day`."""
    return rails.weekday(day) in run_days(name)


def run_id(name: str, day: dt.date) -> str:
    try:
        template = schedules()[name]["run_id"]
    except KeyError:
        raise ScheduleError(f"no payout schedule {name!r}") from None
    return template.replace("{date}", day.isoformat())


def scheduled_run(event: dict, today: dt.date) -> dict:
    """The run a scheduled event asks for: {"schedule", "date", "run_id"}.

    {"schedule": "weekly"} is today's weekly run; "date" (YYYY-MM-DD) names another day, for a run
    that was missed. Refused: a date in the future (a payout is never made ahead of its day), and a
    day whose run another rule starts (one run, one run id, per day).
    """
    name = event.get("schedule")
    if name not in schedules():
        raise ScheduleError(f"no payout schedule {name!r}")
    day = today
    if event.get("date"):
        try:
            day = dt.date.fromisoformat(str(event["date"]))
        except ValueError:
            raise ScheduleError(f"{event['date']!r} is not a date (YYYY-MM-DD)") from None
        if day > today:
            raise ScheduleError(f"a scheduled run for {day} cannot run before that day")
    if starting_schedule(day) != name:
        raise ScheduleError(f"the {name} rule starts no run on {rails.weekday(day)} {day}: that day's run is "
                            f"{starting_schedule(day) or 'none'}")
    return {"schedule": name, "date": day.isoformat(), "run_id": run_id(name, day)}


def due_merchant(merchant_terms: dict | None, day: dt.date) -> bool:
    """Whether the scheduled run of `day` pays this merchant."""
    name, _ = schedule_of(merchant_terms)
    return is_due(name, day)


def starting_schedule(day: dt.date) -> str | None:
    """The schedule whose rule starts the run of `day` (RULE_DAYS), or None: no run that day."""
    for name, days in RULE_DAYS.items():
        if rails.weekday(day) in days:
            return name
    return None


def problems(all_terms: list[dict]) -> list[dict]:
    """Merchants whose terms name a schedule or a rail the registry does not list."""
    found = []
    for row in all_terms:
        _, problem = schedule_of(row)
        if problem:
            found.append({"merchant_id": row["merchant_id"], "field": "payout_schedule",
                          "value": row.get("payout_schedule"), "read_as": default_schedule()})
        named_rail = row.get("payout_rail")
        if named_rail not in (None, "") and not rails.is_listed(named_rail):
            found.append({"merchant_id": row["merchant_id"], "field": "payout_rail", "value": named_rail,
                          "read_as": named_rail})
    return found
