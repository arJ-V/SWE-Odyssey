import datetime as dt

import pytest

from featurely import clock


def test_now_follows_featurely_now(monkeypatch):
    monkeypatch.setenv("FEATURELY_NOW", "2026-03-02T06:00:00Z")
    assert clock.now() == dt.datetime(2026, 3, 2, 6, 0, tzinfo=dt.timezone.utc)


def test_parse_requires_a_zone():
    with pytest.raises(ValueError):
        clock.parse("2026-03-02T06:00:00")
    assert clock.parse("2026-03-01T18:00:00-06:00") == dt.datetime(2026, 3, 2, 0, 0, tzinfo=dt.timezone.utc)


def test_round_trips():
    t = dt.datetime(2026, 3, 2, 2, 0, tzinfo=dt.timezone.utc)
    assert clock.to_ms(t) == 1772416800000
    assert clock.from_ms(1772416800000) == t
    assert clock.iso(t) == "2026-03-02T02:00:00Z"
    assert clock.to_naive_utc(t) == dt.datetime(2026, 3, 2, 2, 0)


def test_days_are_utc_days():
    assert clock.utc_day(1772416800000) == "20260302"
    assert clock.day_start(dt.datetime(2026, 3, 2, 23, 59, tzinfo=dt.timezone.utc)) == \
        dt.datetime(2026, 3, 2, tzinfo=dt.timezone.utc)


def test_durations():
    assert clock.duration("30m") == dt.timedelta(minutes=30)
    assert clock.duration("48h") == dt.timedelta(hours=48)
    assert clock.duration("7d") == dt.timedelta(days=7)
