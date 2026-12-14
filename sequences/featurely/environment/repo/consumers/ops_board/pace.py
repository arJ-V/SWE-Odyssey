"""Pace and projection for the board (ADR 0015, docs/runbooks/ops-board.md "Pace and projection").

Three numbers per zone and desk, all from the board's own values; none of them is a feature:

- day pace: orders today per hour since 00:00Z;
- recent pace: the change of the zone's orders today over about the last `recent_window`, from the
  board's snapshots (consumers/ops_board/history.py). It can be negative: a cancellation takes an
  order off the board;
- projection: today's orders so far divided by the share of a day's orders dispatch expects to have
  been placed by now (board.yaml `day_curve_percent`), once that share reaches
  `projection_from_share`. It is a planning aid for the evening crews, not a forecast model: it
  knows nothing about the weather, the day of the week or a promotion, and the runbook says so.

Everything here is a pure function of its arguments; the clock is the caller's (featurely.clock).
"""

from __future__ import annotations

import dataclasses
import datetime as dt

from featurely import clock

HOUR = dt.timedelta(hours=1)
MIN_ELAPSED = dt.timedelta(minutes=30)


def normalise_curve(percent) -> tuple[float, ...]:
    """board.yaml's 24 numbers (any non-negative scale) as shares that sum to 1."""
    values = [float(v) for v in percent]
    if len(values) != 24:
        raise ValueError(f"day_curve_percent needs 24 values (one per UTC hour), got {len(values)}")
    if any(v < 0 for v in values):
        raise ValueError("day_curve_percent has a negative value")
    total = sum(values)
    if total <= 0:
        raise ValueError("day_curve_percent sums to zero")
    return tuple(v / total for v in values)


def share_through(curve: tuple[float, ...], at: dt.datetime) -> float:
    """The share of a UTC day's orders expected to have been placed by `at`: the whole hours before
    `at`'s hour, and the part of its own hour that has gone, at an even rate within the hour."""
    at = clock.as_utc(at)
    start = clock.day_start(at)
    elapsed = at - start
    hours, rest = divmod(elapsed, HOUR)
    share = sum(curve[:hours])
    if hours < 24:
        share += curve[hours] * (rest / HOUR)
    return min(1.0, share)


def projection(orders: int, share: float, from_share: float) -> int | None:
    """Today's orders at the end of the UTC day at the curve's rate, or None before `from_share` of
    the day's orders is expected (too early to say) and for a zone with no orders yet."""
    if share < from_share or share <= 0 or orders <= 0:
        return None
    return max(orders, round(orders / share))


def day_pace(orders: int, at: dt.datetime) -> float | None:
    """Orders per hour since 00:00Z; None in the first half hour of the day."""
    at = clock.as_utc(at)
    elapsed = at - clock.day_start(at)
    if elapsed < MIN_ELAPSED:
        return None
    return round(orders / (elapsed / HOUR), 2)


@dataclasses.dataclass(frozen=True)
class Base:
    """The snapshot a recent pace is measured from."""

    at: dt.datetime
    orders: int


def recent_base(series: list[tuple[dt.datetime, int]], at: dt.datetime, window: dt.timedelta) -> Base | None:
    """From a zone's snapshots of `at`'s UTC day ((instant, orders), in order), the one to measure
    the recent pace from: the latest taken at least `window` before `at`; else, early in the day,
    the earliest taken at least half a window before `at`; else None. Snapshots of another day
    never count: the counters start again at 00:00Z."""
    at = clock.as_utc(at)
    start = clock.day_start(at)
    same_day = [(t, n) for t, n in series if start <= clock.as_utc(t) < at]
    full = [(t, n) for t, n in same_day if at - clock.as_utc(t) >= window]
    if full:
        t, n = full[-1]
        return Base(clock.as_utc(t), n)
    half = [(t, n) for t, n in same_day if at - clock.as_utc(t) >= window / 2]
    if half:
        t, n = half[0]
        return Base(clock.as_utc(t), n)
    return None


def recent_pace(orders: int, base: Base | None, at: dt.datetime) -> float | None:
    """Orders per hour from `base` to now; None without a base."""
    if base is None:
        return None
    elapsed = clock.as_utc(at) - base.at
    if elapsed <= dt.timedelta(0):
        return None
    return round((orders - base.orders) / (elapsed / HOUR), 2)


def trend(day: float | None, recent: float | None) -> str:
    """"rising", "easing" or "steady": the recent pace against the day's, with a band of a quarter
    of the day pace (at least one order an hour) so a single order does not flip it; "" when either
    is unknown."""
    if day is None or recent is None:
        return ""
    band = max(1.0, abs(day) * 0.25)
    if recent > day + band:
        return "rising"
    if recent < day - band:
        return "easing"
    return "steady"
