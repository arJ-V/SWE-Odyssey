"""The zone directory (consumers/ops_board/directory.py, zones.yaml): parsing, what a zone runs on a day,
thresholds, and every problem the check reports; the real zones.yaml checks clean."""

import datetime as dt

import pytest
import yaml

from consumers.ops_board import directory as directory_module
from featurely import registry
from featurely.errors import UsageError
from tests.ops_board_fakes import DIRECTORY, directory

DAY = dt.date(2026, 1, 15)


def test_the_repository_directory_has_no_problems():
    found = directory_module.load()
    assert directory_module.problems(found, registry.load(), today=DAY) == []
    assert found.zones and found.desks
    assert all(zone.desk in found.desks for zone in found.zones.values())


def test_the_repository_directory_lists_every_zone_the_board_listed():
    # The board's zones moved from board.yaml to the directory: every area keeps its three zones.
    found = directory_module.load()
    areas = {}
    for zone in found.zones.values():
        areas.setdefault(zone.area, []).append(zone.id)
    assert len(areas) == 8 and all(len(ids) == 3 for ids in areas.values())


def test_parse_reads_desks_and_zones():
    d = directory()
    assert list(d.desks) == ["east", "west"]
    zone = d.zone("z_alder_02")
    assert (zone.name, zone.desk, zone.area, zone.couriers) == ("Alder Wharf", "east", "alder", 3)
    assert zone.opened == dt.date(2024, 1, 2)
    assert zone.neighbours == ("z_alder_01", "z_birch_01")
    assert d.desk_of("z_birch_01") == "west" and d.desk_of("z_nowhere_01") == ""
    assert d.areas() == ["alder", "birch", "cedar"]
    assert [z.id for z in d.desk_zones("east")] == ["z_alder_01", "z_alder_02"]
    assert d.parse_problems == []


def test_runs_on_follows_opened_and_retired():
    d = directory()
    assert d.zone("z_alder_01").runs_on(DAY)
    assert not d.zone("z_cedar_01").runs_on(DAY)                     # retired in 2025
    assert d.zone("z_cedar_01").runs_on(dt.date(2025, 6, 29))       # the day before it retired
    assert not d.zone("z_cedar_02").runs_on(DAY)                     # opens on 25 January
    assert d.zone("z_cedar_02").runs_on(dt.date(2026, 1, 25))
    assert d.zone("z_birch_02").runs_on(DAY)                         # paused zones still run
    assert d.board_zones(DAY) == ["z_alder_01", "z_alder_02", "z_birch_01", "z_birch_02"]


def test_paused_until_is_inclusive():
    zone = directory().zone("z_birch_02")
    assert zone.paused_on(dt.date(2026, 1, 20))
    assert not zone.paused_on(dt.date(2026, 1, 21))
    forever = directory_module.Zone("z_alder_09", "x", "east", status="paused")
    assert forever.paused_on(dt.date(2030, 1, 1))


def test_thresholds_zone_over_desk_over_board():
    d = directory()
    assert d.thresholds("z_alder_02", 40, 0.75) == directory_module.Thresholds(8, 12)    # its own
    assert d.thresholds("z_alder_01", 40, 0.75) == directory_module.Thresholds(15, 20)   # its desk's
    assert d.thresholds("z_birch_01", 40, 0.75) == directory_module.Thresholds(30, 40)   # the board's
    assert d.thresholds("z_unknown_01", 10, 0.5) == directory_module.Thresholds(5, 10)   # not listed
    assert d.thresholds("z_unknown_01", 1, 0.5) == directory_module.Thresholds(1, 1)


@pytest.mark.parametrize("orders, level", [(0, "normal"), (14, "normal"), (15, "watch"), (19, "watch"),
                                           (20, "busy"), (90, "busy")])
def test_levels(orders, level):
    assert directory_module.Thresholds(15, 20).level(orders) == level


def test_watch_at_not_below_busy_falls_back_to_the_share():
    d = directory_module.parse({"desks": {"a": {"name": "A", "busy_at": 10, "watch_at": 10}},
                                "zones": {"z_alder_01": {"name": "x", "desk": "a", "opened": "2024-01-01"}}})
    assert d.thresholds("z_alder_01", 40, 0.5) == directory_module.Thresholds(5, 10)


def _problems(text: str, **kwargs) -> list[str]:
    return [str(p) for p in directory_module.problems(directory_module.parse(yaml.safe_load(text)), **kwargs)]


def test_the_fixture_directory_reports_only_the_lapsed_pause():
    assert _problems(DIRECTORY) == []
    assert _problems(DIRECTORY, today=dt.date(2026, 1, 21)) == [
        "zones.z_birch_02: was paused until 2026-01-20: set it active again, or a new until"]


@pytest.mark.parametrize("entry, expected", [
    ({"name": "x", "desk": "east", "opened": "2024-01-01", "colour": "red"}, "unknown field 'colour'"),
    ({"desk": "east", "opened": "2024-01-01"}, "has no name"),
    ({"name": "x", "opened": "2024-01-01"}, "has no desk"),
    ({"name": "x", "desk": "south", "opened": "2024-01-01"}, "desk 'south' is not one of desks (east, west)"),
    ({"name": "x", "desk": "east"}, "has no opened date"),
    ({"name": "x", "desk": "east", "opened": "spring"}, "opened 'spring' is not a date (YYYY-MM-DD)"),
    ({"name": "x", "desk": "east", "opened": "2024-01-01", "couriers": -1}, "couriers -1 is not a whole number"),
    ({"name": "x", "desk": "east", "opened": "2024-01-01", "busy_at": 0}, "busy_at 0 is not a positive number"),
    ({"name": "x", "desk": "east", "opened": "2024-01-01", "status": "closed"},
     "status 'closed' is not one of active, paused, retired"),
    ({"name": "x", "desk": "east", "opened": "2024-01-01", "status": "paused"}, "is paused without a note saying why"),
    ({"name": "x", "desk": "east", "opened": "2024-01-01", "until": "2026-02-01"},
     "has until 2026-02-01 but is not paused"),
    ({"name": "x", "desk": "east", "opened": "2024-01-01", "status": "retired"}, "is retired without a retired date"),
    ({"name": "x", "desk": "east", "opened": "2024-01-01", "status": "retired", "retired": "2023-12-01"},
     "retired 2023-12-01 is not after opened 2024-01-01"),
    ({"name": "x", "desk": "east", "opened": "2024-01-01", "retired": "2025-01-01"},
     "has a retired date (2025-01-01) but status active"),
    ({"name": "x", "desk": "east", "opened": "2024-01-01", "busy_at": 5, "watch_at": 5},
     "watch_at 5 is not below busy_at 5"),
    ({"name": "x", "desk": "east", "opened": "2024-01-01", "neighbours": ["z_alder_09"]}, "lists itself as a neighbour"),
    ({"name": "x", "desk": "east", "opened": "2024-01-01", "neighbours": ["z_elm_01"]},
     "neighbour z_elm_01 is not in the directory"),
    ({"name": "x", "desk": "east", "opened": "2024-01-01", "neighbours": ["z_alder_01"]},
     "neighbour z_alder_01 does not list it back"),
    ({"name": "x", "desk": "east", "opened": "2024-01-01", "neighbours": "z_alder_01"}, "neighbours is not a list"),
    ({"name": "Alder Cross", "desk": "east", "opened": "2024-01-01"},
     "has the same name as z_alder_01 ('Alder Cross')"),
])
def test_zone_problems(entry, expected):
    data = yaml.safe_load(DIRECTORY)
    data["zones"]["z_alder_09"] = entry
    found = [str(p) for p in directory_module.problems(directory_module.parse(data))]
    assert f"zones.z_alder_09: {expected}" in found, found


def test_a_neighbour_listed_twice_and_a_retired_neighbour():
    data = yaml.safe_load(DIRECTORY)
    data["zones"]["z_alder_01"]["neighbours"] = ["z_alder_02", "z_alder_02", "z_cedar_01"]
    data["zones"]["z_cedar_01"]["neighbours"] = ["z_alder_01"]
    found = [str(p) for p in directory_module.problems(directory_module.parse(data))]
    assert "zones.z_alder_01: lists neighbour z_alder_02 twice" in found
    assert "zones.z_alder_01: neighbour z_cedar_01 is retired" in found
    assert not [p for p in found if p.startswith("zones.z_cedar_01")]       # a retired zone may list one


def test_zone_ids_against_the_registry():
    data = yaml.safe_load(DIRECTORY)
    data["zones"]["zone-9"] = {"name": "x", "desk": "east", "opened": "2024-01-01"}
    found = [str(p) for p in directory_module.problems(directory_module.parse(data), registry.load())]
    assert "zones.zone-9: is not a zone id (z_<area>_<nn>)" in found


def test_desk_problems():
    data = yaml.safe_load(DIRECTORY)
    data["desks"]["south"] = {"channel": "#x", "busy_at": 10, "watch_at": 12, "pager": "y"}
    found = [str(p) for p in directory_module.problems(directory_module.parse(data))]
    assert {"desks.south: unknown field 'pager'", "desks.south: has no name", "desks.south: runs no zone",
            "desks.south: watch_at 12 is not below busy_at 10"} <= set(found)


def test_a_document_that_is_not_a_directory():
    assert [str(p) for p in directory_module.problems(directory_module.parse(["a"]))] == [
        "zones.yaml: is not a mapping with desks and zones", "zones.yaml: lists no desks"]
    d = directory_module.parse({"desks": [], "zones": {"z_alder_01": "x"}})
    assert {"zones.yaml#desks: is not a mapping of desk ids", "zones.z_alder_01: is not a mapping"} <= \
        {str(p) for p in d.parse_problems}


def test_load_refuses_a_file_that_is_not_yaml(tmp_path):
    bad = tmp_path / "zones.yaml"
    bad.write_text("desks: [unclosed\n")
    with pytest.raises(UsageError, match="not valid YAML"):
        directory_module.load(bad)
    with pytest.raises(UsageError, match="no zone directory"):
        directory_module.load(tmp_path / "missing.yaml")


def test_as_dict_round_trips_the_fields():
    out = directory().as_dict()
    assert [d["id"] for d in out["desks"]] == ["east", "west"]
    birch = next(z for z in out["zones"] if z["id"] == "z_birch_02")
    assert birch["status"] == "paused" and birch["until"] == "2026-01-20" and birch["area"] == "birch"
