"""Pace and projection (consumers/ops_board/pace.py): the day curve, the share of the day by an instant,
projection, day pace, the base of the recent pace, and the trend."""

import datetime as dt

import pytest

from consumers.ops_board import board as board_module, pace
from tests.ops_board_fakes import at

FLAT = tuple([1 / 24] * 24)


def test_normalise_curve():
    curve = pace.normalise_curve([2] * 12 + [0] * 12)
    assert sum(curve) == pytest.approx(1.0) and curve[0] == pytest.approx(1 / 12) and curve[12] == 0
    with pytest.raises(ValueError, match="24 values"):
        pace.normalise_curve([1] * 23)
    with pytest.raises(ValueError, match="negative"):
        pace.normalise_curve([1] * 23 + [-1])
    with pytest.raises(ValueError, match="sums to zero"):
        pace.normalise_curve([0] * 24)


def test_the_board_curve_is_well_formed():
    conf = board_module.config()
    assert len(conf.day_curve) == 24 and sum(conf.day_curve) == pytest.approx(1.0)
    assert 0 < conf.projection_from_share < 1


@pytest.mark.parametrize("hour, minute, share", [(0, 0, 0.0), (6, 0, 0.25), (12, 0, 0.5), (12, 30, 12.5 / 24),
                                                 (23, 59, (23 + 59 / 60) / 24)])
def test_share_through_a_flat_day(hour, minute, share):
    assert pace.share_through(FLAT, at(10, hour, minute)) == pytest.approx(share)


def test_share_through_a_skewed_day():
    curve = pace.normalise_curve([10, 30] + [0] * 21 + [60])
    assert pace.share_through(curve, at(10, 1, 0)) == pytest.approx(0.10)
    assert pace.share_through(curve, at(10, 1, 30)) == pytest.approx(0.25)
    assert pace.share_through(curve, at(10, 22, 0)) == pytest.approx(0.40)
    assert pace.share_through(curve, at(10, 23, 30)) == pytest.approx(0.70)


def test_share_through_reads_any_zone_as_utc():
    chicago = dt.timezone(dt.timedelta(hours=-6))
    local = dt.datetime(2026, 1, 9, 18, 0, tzinfo=chicago)           # 00:00Z on the 10th
    assert pace.share_through(FLAT, local) == 0.0


def test_projection():
    assert pace.projection(10, 0.2, 0.25) is None                     # too early
    assert pace.projection(0, 0.5, 0.25) is None                      # nothing to project
    assert pace.projection(10, 0.5, 0.25) == 20
    assert pace.projection(10, 1.0, 0.25) == 10
    assert pace.projection(7, 0.99, 0.25) == 7                        # never below what is there


def test_day_pace():
    assert pace.day_pace(5, at(10, 0, 20)) is None
    assert pace.day_pace(6, at(10, 0, 30)) == 12.0
    assert pace.day_pace(9, at(10, 6, 0)) == 1.5


def test_recent_base_prefers_a_full_window():
    series = [(at(10, 4, 0), 3), (at(10, 4, 45), 5), (at(10, 5, 0), 6), (at(10, 5, 30), 9)]
    base = pace.recent_base(series, at(10, 6, 0), dt.timedelta(hours=1))
    assert base == pace.Base(at(10, 5, 0), 6)
    assert pace.recent_pace(10, base, at(10, 6, 0)) == 4.0


def test_recent_base_early_in_the_day_takes_half_a_window():
    series = [(at(10, 0, 15), 1), (at(10, 0, 30), 2)]
    assert pace.recent_base(series, at(10, 0, 50), dt.timedelta(hours=1)) == pace.Base(at(10, 0, 15), 1)
    assert pace.recent_base(series, at(10, 0, 40), dt.timedelta(hours=1)) is None


def test_recent_base_ignores_other_days_and_the_future():
    series = [(at(9, 23, 0), 40), (at(10, 7, 0), 3)]
    assert pace.recent_base(series, at(10, 6, 0), dt.timedelta(hours=1)) is None


def test_recent_pace_can_fall():
    base = pace.Base(at(10, 5, 0), 8)
    assert pace.recent_pace(6, base, at(10, 5, 30)) == -4.0
    assert pace.recent_pace(6, None, at(10, 5, 30)) is None
    assert pace.recent_pace(6, pace.Base(at(10, 5, 30), 1), at(10, 5, 30)) is None


@pytest.mark.parametrize("day, recent, expected", [(None, 3.0, ""), (3.0, None, ""), (8.0, 8.5, "steady"),
                                                   (8.0, 11.0, "rising"), (8.0, 5.0, "easing"),
                                                   (0.5, 1.4, "steady"), (0.5, 1.6, "rising")])
def test_trend(day, recent, expected):
    assert pace.trend(day, recent) == expected
