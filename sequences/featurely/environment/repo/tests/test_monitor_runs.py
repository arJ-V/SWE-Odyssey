"""The checks over the offline runs (ADR 0002, 0009): `freshness` against the serving rule and the lock,
and `nulls`, on a fixture store with daily runs of two batch versions of different lags."""

import datetime as dt

import pytest

from featurely import config
from featurely.monitor import context, freshness, lockfile, nulls, spec
from monitor_fakes import DAYS, SESSIONS, FakeRedis, add_run, day, ids


@pytest.fixture()
def cfg(tmp_path, monkeypatch):
    monkeypatch.setenv("FEATURELY_HOME", str(tmp_path))
    monkeypatch.setenv("FEATURELY_NOW", "2026-01-10T06:00:00Z")
    cfg = config.load()
    cfg._redis = FakeRedis()
    lock = lockfile.load(cfg.repo)
    for back in range(16):          # daily runs from 26 December to 10 January
        cutoff = day(10) - dt.timedelta(days=back)
        rows = {e: back for e in ids(1, 20)}
        add_run(cfg, SESSIONS, cutoff, rows, lock=lock)
        add_run(cfg, DAYS, cutoff, rows, lock=lock)
    return cfg


def _measure(cfg, check, at, refs=(SESSIONS, DAYS)):
    ctx = context.make(cfg, at=at, refs=list(refs), spec=spec.parse({}))
    return {(m.ref, m.metric): m for m in check.measure(ctx)}


def test_the_run_in_force_its_age_and_headroom(cfg):
    found = _measure(cfg, freshness, day(10, 6))
    assert found[(SESSIONS, "run_in_force")].value == 1
    assert found[(SESSIONS, "run_age_hours")].value == 6.0
    assert found[(SESSIONS, "ttl_headroom_hours")].value == 42.0
    assert found[(SESSIONS, "missing_cutoffs")].value == 0
    assert found[(SESSIONS, "runs_off_lock")].value == 0 and found[(SESSIONS, "in_force_off_lock")].value == 0


def test_each_version_is_served_after_its_own_lag(cfg):
    found = _measure(cfg, freshness, day(10, 1))
    assert found[(SESSIONS, "run_age_hours")].value == 1.0, "served from C + 30m"
    assert found[(DAYS, "run_age_hours")].value == 25.0, "served from C + 3h: yesterday's run is in force"
    assert found[(DAYS, "missing_cutoffs")].value == 0, "today's cutoff is not due before C + 3h"


def test_a_failed_night_is_a_missing_cutoff_and_the_run_before_stays_in_force(cfg):
    from featurely.offline import db
    con = db.connect(cfg)
    con.execute("DELETE FROM meta.runs WHERE ref = ? AND as_of = ?", [SESSIONS, dt.datetime(2026, 1, 10)])
    con.execute("DELETE FROM meta.runs WHERE ref = ? AND as_of = ?", [SESSIONS, dt.datetime(2026, 1, 7)])
    con.close()
    found = _measure(cfg, freshness, day(10, 6))
    assert found[(SESSIONS, "missing_cutoffs")].value == 2
    assert "2026-01-07" in found[(SESSIONS, "missing_cutoffs")].note
    assert found[(SESSIONS, "run_age_hours")].value == 30.0
    assert found[(DAYS, "missing_cutoffs")].value == 0


def test_nothing_in_force_once_the_ttl_has_run_out(cfg):
    found = _measure(cfg, freshness, day(12, 0, 30))
    assert found[(SESSIONS, "run_in_force")].value == 0
    assert found[(SESSIONS, "run_age_hours")].value is None
    assert "no run in force" in found[(SESSIONS, "ttl_headroom_hours")].note
    assert found[(SESSIONS, "missing_cutoffs")].value == 2


def test_runs_under_a_definition_the_lock_no_longer_records(cfg):
    add_run(cfg, SESSIONS, day(10), {e: 1 for e in ids(1, 20)}, sha="0" * 64)
    add_run(cfg, SESSIONS, day(9), {e: 1 for e in ids(1, 20)}, sha="0" * 64)
    found = _measure(cfg, freshness, day(10, 6))
    assert found[(SESSIONS, "in_force_off_lock")].value == 1
    assert found[(SESSIONS, "runs_off_lock")].value == 2 and "000000000000" in found[(SESSIONS, "runs_off_lock")].note
    assert found[(DAYS, "in_force_off_lock")].value == 0


def test_the_window_is_the_settings_history(cfg):
    ctx = context.make(cfg, at=day(10, 6), refs=[SESSIONS], spec=spec.parse({"settings": {"history_days": 3}}))
    assert ctx.window_start == dt.datetime(2026, 1, 8)
    found = {m.metric: m.value for m in freshness.measure(ctx)}
    assert found["missing_cutoffs"] == 0


def test_null_rate_and_its_change(cfg):
    rows = {e: (None if i < 5 else 3) for i, e in enumerate(ids(1, 20))}
    add_run(cfg, SESSIONS, day(10), rows)
    found = _measure(cfg, nulls, day(10, 6))
    assert found[(SESSIONS, "null_rate")].value == 0.25
    assert found[(SESSIONS, "null_rate_change")].value == 0.25
    assert found[(SESSIONS, "row_change")].value == 0.0
    assert found[(DAYS, "null_rate")].value == 0.0


def test_row_change_against_the_usual_rows(cfg):
    add_run(cfg, SESSIONS, day(10), {e: 1 for e in ids(1, 8)})
    found = _measure(cfg, nulls, day(10, 6))
    assert found[(SESSIONS, "row_change")].value == pytest.approx(-0.6)
    assert "8 rows, usually 20" in found[(SESSIONS, "row_change")].note


def test_nulls_without_a_run_in_force(cfg):
    found = _measure(cfg, nulls, day(20))
    assert all(found[(SESSIONS, m)].value is None for m in ("null_rate", "null_rate_change", "row_change"))


def test_a_store_without_runs(tmp_path, monkeypatch):
    monkeypatch.setenv("FEATURELY_HOME", str(tmp_path))
    cfg = config.load()
    from featurely.offline import db
    con = db.connect(cfg)
    con.close()
    ctx = context.make(cfg, at=day(10, 6), refs=[SESSIONS], spec=spec.parse({}))
    found = {m.metric: m for m in freshness.measure(ctx)}
    assert found["run_in_force"].value == 0 and found["missing_cutoffs"].value == 14
