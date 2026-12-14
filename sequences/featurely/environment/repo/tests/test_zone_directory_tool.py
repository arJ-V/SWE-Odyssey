"""tools/zone_directory.py: the directory as Markdown, the diff of a change, the lending groups."""

import yaml

from tests.ops_board_fakes import DIRECTORY, directory
from tools import zone_directory as tool


def test_table_per_desk():
    text = tool.table(directory())
    assert text.index("## East desk (#fixture-east, busy at 20)") < text.index("## West desk (#fixture-west)")
    assert "| z_alder_02 | Alder Wharf | 2024-01-02 | 3 | active | 12 | z_alder_01, z_birch_01 |  |" in text
    assert "| z_birch_02 | Birch End | 2024-05-07 | 2 | paused until 2026-01-20 |  |  | bridge works <closed> |" in text
    assert "z_alder_01" not in tool.table(directory(), "west")


def test_table_escapes_pipes():
    data = yaml.safe_load(DIRECTORY)
    data["zones"]["z_alder_01"]["note"] = "north | south"
    assert "north \\| south" in tool.table(tool.directory_module.parse(data))


def test_diff():
    data = yaml.safe_load(DIRECTORY)
    data["zones"]["z_alder_01"]["couriers"] = 6
    data["zones"]["z_birch_02"]["status"] = "active"
    del data["zones"]["z_birch_02"]["until"]
    del data["zones"]["z_cedar_01"]
    data["zones"]["z_alder_03"] = {"name": "Alder Mews", "desk": "east", "opened": "2026-02-01"}
    data["desks"]["east"]["channel"] = "#east"
    lines = tool.diff(directory(), tool.directory_module.parse(data))
    assert lines == [
        "~ desk east channel: #fixture-east -> #east",
        "+ zone z_alder_03",
        "- zone z_cedar_01",
        "~ zone z_alder_01 couriers: 4 -> 6",
        "~ zone z_birch_02 status: paused -> active",
        "~ zone z_birch_02 until: 2026-01-20 -> (none)",
    ]
    assert tool.diff(directory(), directory()) == []


def test_lending_groups():
    groups = tool.lending_groups(directory())
    assert groups == [["z_alder_01", "z_alder_02", "z_birch_01"], ["z_birch_02"], ["z_cedar_02"]]


def test_the_repository_directory_is_one_lending_group():
    groups = tool.lending_groups(tool.directory_module.load())
    assert len(groups) == 1 and len(groups[0]) == 24


def test_main(tmp_path, capsys):
    old = tmp_path / "old.yaml"
    old.write_text(DIRECTORY)
    new = tmp_path / "new.yaml"
    data = yaml.safe_load(DIRECTORY)
    data["zones"]["z_alder_01"]["desk"] = "south"
    new.write_text(yaml.safe_dump(data))
    assert tool.main(["diff", str(old), str(new)]) == 1
    out = capsys.readouterr().out
    assert "~ zone z_alder_01 desk: east -> south" in out and "problem: zones.z_alder_01: desk 'south'" in out
    assert tool.main(["diff", str(old), str(old)]) == 0 and "no change" in capsys.readouterr().out
    assert tool.main(["lending", "--file", str(old)]) == 0
    assert "3 groups" in capsys.readouterr().out
    assert tool.main(["table", "--file", str(old), "--desk", "east"]) == 0
    assert "Alder Cross" in capsys.readouterr().out
