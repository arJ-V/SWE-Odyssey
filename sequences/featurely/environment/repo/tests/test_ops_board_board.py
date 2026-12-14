"""The board (consumers/ops_board/board.py and main.py): which zones, their levels, totals and pace, the
board through the real SDK over an online store double, and `run ops_board [--json]` unchanged."""

import dataclasses
import datetime as dt
import json

import pytest

from consumers.ops_board import board as board_module, history, main as ops_board
from featurely import clock, config
from featurely.errors import UsageError
from featurely.online import keys
from featurely.sdk import FeatureClient
from tests.monitor_fakes import FakeRedis
from tests.ops_board_fakes import REF, VIEW, ZoneClient, at, conf, directory


def _board(values, moment=None, **kwargs):
    return board_module.build(conf(), directory(), values, moment or at(15, 6, 0), **kwargs)


def test_zones_to_show_are_the_running_directory_and_every_counter():
    shown = board_module.zones_to_show(directory(), ["z_alder_01", "z_elm_03", "z_cedar_01"], dt.date(2026, 1, 15))
    assert shown == ["z_alder_01", "z_alder_02", "z_birch_01", "z_birch_02", "z_cedar_01", "z_elm_03"]


def test_rows_levels_and_statuses():
    board = _board({"z_alder_01": 16, "z_alder_02": 12, "z_birch_01": 3, "z_birch_02": 0,
                    "z_cedar_01": 2, "z_elm_03": 41})
    rows = {r.zone: r for r in board.rows}
    assert (rows["z_alder_01"].level, rows["z_alder_01"].watch_at, rows["z_alder_01"].busy_at) == ("watch", 15, 20)
    assert rows["z_alder_02"].level == "busy"
    assert rows["z_birch_01"].level == "normal" and rows["z_birch_01"].status == "active"
    assert rows["z_birch_02"].status == "paused"
    assert rows["z_cedar_01"].status == "retired" and rows["z_cedar_01"].listed
    elm = rows["z_elm_03"]
    assert (elm.listed, elm.status, elm.desk, elm.area, elm.name, elm.level) == (False, "unlisted", "", "elm", "", "busy")
    assert board.unlisted == ["z_elm_03"]
    assert board.zones_json() == {"z_alder_01": 16, "z_alder_02": 12, "z_birch_01": 3, "z_birch_02": 0,
                                  "z_cedar_01": 2, "z_elm_03": 41}


def test_a_lapsed_pause_reads_active():
    board = _board({"z_birch_02": 4}, at(25, 6, 0))
    assert board.row("z_birch_02").status == "active"


def test_totals_by_desk_and_area():
    board = _board({"z_alder_01": 21, "z_alder_02": 9, "z_birch_01": 3, "z_birch_02": 1, "z_elm_03": 5})
    desks = {t.key: t for t in board.desks}
    assert (desks["east"].name, desks["east"].zones, desks["east"].orders, desks["east"].busy,
            desks["east"].watch, desks["east"].couriers) == ("East desk", 2, 30, 1, 1, 7)
    assert (desks["west"].orders, desks["west"].couriers) == (4, 7)
    assert desks[""].name == "(no desk)" and desks[""].orders == 5
    assert [a.key for a in board.areas] == ["alder", "birch", "elm"]


def test_pace_and_projection_at_a_quarter_of_the_day():
    board = _board({"z_alder_01": 12, "z_birch_01": 0})
    row = board.row("z_alder_01")
    assert board.share == pytest.approx(0.25)
    assert (row.day_pace, row.projected) == (2.0, 48)
    assert board.row("z_birch_01").projected is None
    assert {t.key: t.projected for t in board.desks} == {"east": 48, "west": None}


def test_recent_pace_from_the_history():
    day = history.Day(dt.date(2026, 1, 15), [history.Snapshot(at(15, 5, 0), {"z_alder_01": 4}),
                                             history.Snapshot(at(15, 5, 30), {"z_alder_01": 8})])
    row = _board({"z_alder_01": 12}, today=day).row("z_alder_01")
    assert (row.recent_pace, row.trend) == (8.0, "rising")


def test_only_filters_and_recomputes_totals():
    board = _board({"z_alder_01": 21, "z_alder_02": 9, "z_birch_01": 3, "z_birch_02": 1})
    east = board.only(desk="east")
    assert [r.zone for r in east.rows] == ["z_alder_01", "z_alder_02"] and [t.key for t in east.desks] == ["east"]
    assert [r.zone for r in board.only(level="busy").rows] == ["z_alder_01"]
    assert [r.zone for r in board.only(area="birch", level="normal").rows] == ["z_birch_01", "z_birch_02"]
    out = east.as_dict()
    assert out["ref"] == REF and out["zones"] == {"z_alder_01": 21, "z_alder_02": 9} and out["unlisted"] == []


def test_config_reads_board_yaml():
    c = board_module.config()
    assert c.busy_at >= 1 and c.snapshot_every == dt.timedelta(minutes=15) and c.port > 0


@pytest.mark.parametrize("text, message", [
    ("title: x\n", "needs busy_at"),
    ("busy_at: 0\n", "busy_at must be at least 1"),
    ("busy_at: 10\nwatch_share: 1.5\n", "watch_share"),
    ("busy_at: 10\npage: {refresh_seconds: 1}\n", "hammer"),
    ("busy_at: 10\nhistory: {snapshot_every: 10s}\n", "at least 1m"),
    ("busy_at: 10\nhistory: {snapshot_every: soon}\n", "not a duration"),
    ("busy_at: 10\nday_curve_percent: [1, 2]\n", "24 values"),
])
def test_config_refuses(tmp_path, text, message):
    path = tmp_path / "board.yaml"
    path.write_text(text)
    with pytest.raises(UsageError, match=message):
        board_module.config(path)


def test_read_asks_the_sdk_for_every_zone_once(tmp_path, monkeypatch):
    monkeypatch.setenv("FEATURELY_HOME", str(tmp_path))
    monkeypatch.setenv("FEATURELY_NOW", "2026-01-15T06:00:00Z")
    client = ZoneClient({"z_alder_01": 3, "z_elm_03": 1}, counters=["z_alder_01", "z_elm_03"])
    board = board_module.read(config.load(), conf(), directory=directory(), client=client)
    assert client.calls == [["z_alder_01", "z_alder_02", "z_birch_01", "z_birch_02", "z_elm_03"]]
    assert board.zones_json() == {"z_alder_01": 3, "z_alder_02": 0, "z_birch_01": 0, "z_birch_02": 0, "z_elm_03": 1}
    assert board.at == at(15, 6, 0) and board.problems == 0


# --- through the real SDK ----------------------------------------------------------------------------

def _counters(fake, zone, day, count):
    fake.hset(keys.bucket_key(VIEW, zone, 1), keys.counter_field("zone_orders_today", day, "count"), count)


@pytest.fixture()
def store(tmp_path, monkeypatch):
    monkeypatch.setenv("FEATURELY_HOME", str(tmp_path))
    monkeypatch.setenv("FEATURELY_NOW", "2026-01-15T06:00:00Z")
    fake = FakeRedis()
    monkeypatch.setattr(config.Config, "redis", lambda self: fake)
    _counters(fake, "z_alder_01", "20260115", 7)
    _counters(fake, "z_alder_01", "20260114", 50)       # yesterday's counters do not count today
    _counters(fake, "z_elm_03", "20260115", 2)
    _counters(fake, "z_birch_01", "20260114", 9)        # counters, but none today
    return fake


def test_the_board_through_the_sdk(store):
    cfg = config.load()
    board = board_module.read(cfg, conf(), directory=directory(), client=FeatureClient(cfg))
    assert board.zones_json() == {"z_alder_01": 7, "z_alder_02": 0, "z_birch_01": 0, "z_birch_02": 0, "z_elm_03": 2}


def _run(capsys, argv):
    code = ops_board.main(argv)
    return code, capsys.readouterr()


def test_the_board_json_is_the_old_interface(store, capsys, monkeypatch):
    monkeypatch.setattr(ops_board.directory_module, "load", lambda *a: directory())
    code, out = _run(capsys, ["--json"])
    assert code == 0
    lines = [line for line in out.out.splitlines() if line.startswith("{")]
    assert len(lines) == 1
    data = json.loads(lines[-1])
    assert set(data) == {"at", "ref", "zones"}
    assert data["at"] == "2026-01-15T06:00:00Z" and data["ref"] == REF
    assert data["zones"] == {"z_alder_01": 7, "z_alder_02": 0, "z_birch_01": 0, "z_birch_02": 0, "z_elm_03": 2}


def test_the_board_text(store, capsys, monkeypatch):
    monkeypatch.setattr(ops_board.directory_module, "load", lambda *a: directory())
    code, out = _run(capsys, [])
    lines = out.out.splitlines()
    assert code == 0 and lines[0].endswith("at 2026-01-15T06:00:00Z (zone_orders_today@1)")
    assert lines[1].split() == ["z_alder_01", "7"] and len(lines) == 6


def test_the_full_board_and_desks(store, capsys, monkeypatch):
    monkeypatch.setattr(ops_board.directory_module, "load", lambda *a: directory())
    code, out = _run(capsys, ["board", "--json", "--desk", "east"])
    data = json.loads(out.out)
    assert code == 0 and [r["zone"] for r in data["rows"]] == ["z_alder_01", "z_alder_02"]
    code, out = _run(capsys, ["board"])
    assert code == 0 and "East desk: 7 orders in 2 zones" in out.out and "(not in the directory)" in out.out
    code, out = _run(capsys, ["board", "--desk", "south"])
    assert code == 2 and "no desk 'south'" in out.err
    code, out = _run(capsys, ["desks", "--json"])
    desks = {d["id"]: d for d in json.loads(out.out)["desks"]}
    assert desks["east"]["totals"]["orders"] == 7 and desks["west"]["totals"]["zones"] == 2


def test_zone_zones_snapshot_and_history(store, capsys, monkeypatch):
    monkeypatch.setattr(ops_board.directory_module, "load", lambda *a: directory())
    code, out = _run(capsys, ["zone", "z_alder_01", "--json"])
    found = json.loads(out.out)
    assert code == 0 and found["row"]["orders"] == 7 and [n["zone"] for n in found["neighbours"]] == ["z_alder_02"]
    code, out = _run(capsys, ["zone", "z_cedar_01"])
    assert code == 1 and "is retired" in out.err
    code, out = _run(capsys, ["zones", "--desk", "west"])
    assert code == 0 and "z_birch_02" in out.out and "[paused]" in out.out and "z_alder_01" not in out.out
    code, out = _run(capsys, ["snapshot", "--json"])
    assert code == 0 and json.loads(out.out)["written"] is True
    code, out = _run(capsys, ["snapshot"])
    assert code == 0 and "nothing written" in out.out
    code, out = _run(capsys, ["history", "--zone", "z_alder_01", "--json"])
    assert json.loads(out.out)["series"] == [{"at": "2026-01-15T06:00:00Z", "orders": 7}]
    code, out = _run(capsys, ["history", "--day", "2026-01-14"])
    assert code == 0 and "no snapshots for 2026-01-14" in out.out
    code, out = _run(capsys, ["history", "--day", "yesterday"])
    assert code == 2


def test_check_and_page(store, capsys, tmp_path):
    code, out = _run(capsys, ["check"])
    assert code == 0 and out.out.strip().endswith("0 problem(s)")
    bad = tmp_path / "zones.yaml"
    bad.write_text("desks: {a: {name: A}}\nzones: {z_alder_01: {name: x, desk: b}}\n")
    code, out = _run(capsys, ["check", "--file", str(bad), "--json"])
    problems = json.loads(out.out)["problems"]
    assert code == 1 and {"where": "zones.z_alder_01", "what": "has no opened date"} in problems
    page_file = tmp_path / "out" / "board.html"
    code, out = _run(capsys, ["page", "--out", str(page_file)])
    assert code == 0 and page_file.read_text().startswith("<!doctype html>")


def test_the_cli_reports_store_errors(capsys, monkeypatch, tmp_path):
    monkeypatch.setenv("FEATURELY_HOME", str(tmp_path))

    def broken(cfg):
        raise UsageError("zone_orders_today@1 is not served online")

    monkeypatch.setattr(ops_board, "_client", broken)
    code, out = _run(capsys, ["--json"])
    assert code == 2 and "ops_board: zone_orders_today@1 is not served online" in out.err


def test_the_board_ref_is_declared_for_the_consumer():
    from featurely import registry
    reg = registry.load()
    version = reg.version(board_module.REF)
    assert version.mode == "streaming" and version.view == board_module.VIEW
    assert dataclasses.is_dataclass(board_module.Row) and clock.iso(at(1)) == "2026-01-01T00:00:00Z"
