"""The board's history (consumers/ops_board/history.py): one file per UTC day under the home, written
forward only, read back tolerating a torn line, pruned by age."""

import datetime as dt
import json

import pytest

from consumers.ops_board import history
from featurely import config
from featurely.errors import UsageError
from tests.ops_board_fakes import at


@pytest.fixture()
def cfg(tmp_path, monkeypatch):
    monkeypatch.setenv("FEATURELY_HOME", str(tmp_path))
    return config.load()


def test_record_and_read_a_day(cfg):
    history.record(cfg, {"z_alder_01": 2, "z_birch_01": 0}, at(10, 1, 0))
    history.record(cfg, {"z_alder_01": 5, "z_birch_01": 1}, at(10, 1, 15))
    path = history.path_for(cfg, dt.date(2026, 1, 10))
    assert path == cfg.home / "ops_board" / "history" / "20260110.jsonl"
    lines = [json.loads(line) for line in path.read_text().splitlines()]
    assert lines[0] == {"at": "2026-01-10T01:00:00Z", "ref": "zone_orders_today@1",
                        "zones": {"z_alder_01": 2, "z_birch_01": 0}}
    day = history.read_day(cfg, dt.date(2026, 1, 10))
    assert [s.at for s in day.snapshots] == [at(10, 1, 0), at(10, 1, 15)]
    assert day.series("z_alder_01") == [(at(10, 1, 0), 2), (at(10, 1, 15), 5)]
    assert day.at_or_before(at(10, 1, 10)).zones["z_alder_01"] == 2
    assert day.at_or_before(at(10, 0, 59)) is None
    assert history.last(cfg, dt.date(2026, 1, 10)).at == at(10, 1, 15)


def test_snapshots_go_to_the_utc_day_of_their_instant(cfg):
    history.record(cfg, {"z_alder_01": 30}, at(10, 23, 45))
    history.record(cfg, {"z_alder_01": 0}, at(11, 0, 0))
    assert history.days(cfg) == [dt.date(2026, 1, 10), dt.date(2026, 1, 11)]
    assert history.read_day(cfg, dt.date(2026, 1, 11)).series("z_alder_01") == [(at(11, 0, 0), 0)]


def test_the_same_instant_is_written_once(cfg):
    assert history.record(cfg, {"z_alder_01": 2}, at(10, 1, 0)) is not None
    assert history.record(cfg, {"z_alder_01": 3}, at(10, 1, 0)) is None
    assert len(history.read_day(cfg, dt.date(2026, 1, 10)).snapshots) == 1


def test_the_history_goes_forward(cfg):
    history.record(cfg, {"z_alder_01": 2}, at(10, 2, 0))
    with pytest.raises(UsageError, match="after 2026-01-10T01:00:00Z"):
        history.record(cfg, {"z_alder_01": 1}, at(10, 1, 0))


def test_a_torn_or_foreign_line_is_skipped(cfg):
    history.record(cfg, {"z_alder_01": 2}, at(10, 1, 0))
    path = history.path_for(cfg, dt.date(2026, 1, 10))
    with open(path, "a") as handle:
        handle.write(json.dumps({"at": "2026-01-09T23:00:00Z", "zones": {"z_alder_01": 9}}) + "\n")
        handle.write('{"at": "2026-01-10T01:15:00Z", "zones": {"z_al')
    day = history.read_day(cfg, dt.date(2026, 1, 10))
    assert len(day.snapshots) == 1 and day.unreadable == 2


def test_no_file_is_an_empty_day(cfg):
    day = history.read_day(cfg, dt.date(2026, 1, 10))
    assert day.snapshots == [] and day.unreadable == 0 and day.series("z_alder_01") == []
    assert history.days(cfg) == [] and history.last(cfg, dt.date(2026, 1, 10)) is None


def test_prune_keeps_the_last_days(cfg):
    for d in (5, 6, 7, 8, 9, 10):
        history.record(cfg, {"z_alder_01": d}, at(d, 12, 0))
    (history.root(cfg) / "notes.jsonl").write_text("")
    removed = history.prune(cfg, 3, dt.date(2026, 1, 10))
    assert [p.name for p in removed] == ["20260105.jsonl", "20260106.jsonl", "20260107.jsonl"]
    assert history.days(cfg) == [dt.date(2026, 1, 8), dt.date(2026, 1, 9), dt.date(2026, 1, 10)]
    assert (history.root(cfg) / "notes.jsonl").exists()
    with pytest.raises(UsageError):
        history.prune(cfg, 0, dt.date(2026, 1, 10))


def test_snapshots_hold_no_customer(cfg):
    snap = history.record(cfg, {"z_alder_01": 1}, at(10, 1, 0))
    assert set(snap.as_dict()) == {"at", "ref", "zones"}
