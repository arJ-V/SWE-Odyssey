"""The board page (consumers/ops_board/page.py): sections per desk, the zones the directory does not
list, the problems banner, a zone's page, and escaping of everything people type."""

import datetime as dt
import re

import yaml

from consumers.ops_board import board as board_module, directory as directory_module, history, page
from tests.ops_board_fakes import DIRECTORY, at, conf, directory


def _board(values, d=None, **kwargs):
    return board_module.build(conf(), d or directory(), values, at(15, 6, 0), **kwargs)


def test_a_section_per_desk_with_its_total():
    text = page.render_board(_board({"z_alder_01": 21, "z_alder_02": 9, "z_birch_01": 3}), directory())
    assert text.startswith("<!doctype html>") and text.rstrip().endswith("</html>")
    assert text.index("<h2>East desk") < text.index("<h2>West desk")
    assert "#fixture-east" in text
    assert re.search(r'<tr class="busy"><td><a href="/zones/z_alder_01">', text)
    assert re.search(r'<tr class="watch"><td><a href="/zones/z_alder_02">', text)
    assert "2 zones, 1 busy, 1 watch" in text
    assert "about 25% of a day" in text and 'content="30"' in text


def test_no_refresh_for_a_saved_page():
    text = page.render_board(_board({"z_alder_01": 1}), directory(), refresh=None)
    assert "http-equiv" not in text


def test_one_desk():
    text = page.render_board(_board({"z_alder_01": 1, "z_birch_01": 2, "z_elm_03": 4}), directory(), desk="west")
    assert "Birch Hollow" in text and "Alder Cross" not in text and "Not in the zone directory" not in text


def test_zones_not_in_the_directory_are_listed_last():
    text = page.render_board(_board({"z_alder_01": 1, "z_elm_03": 4}), directory())
    assert text.index("Not in the zone directory") > text.index("<h2>East desk")
    assert 'class="tag">not in the directory<' in text


def test_the_problems_banner():
    text = page.render_board(_board({"z_alder_01": 1}, problems=2), directory())
    assert "The zone directory has 2 problem(s)" in text and "/v1/directory/problems" in text


def test_an_empty_board():
    empty = directory_module.parse({"desks": {"a": {"name": "A"}}, "zones": {}})
    text = page.render_board(board_module.build(conf(), empty, {}, at(15, 6, 0)), empty)
    assert "No zone to show" in text


def test_everything_people_type_is_escaped():
    data = yaml.safe_load(DIRECTORY)
    data["desks"]["east"]["name"] = "East <b>desk</b>"
    data["zones"]["z_alder_01"]["name"] = 'Alder "Cross" & <script>x()</script>'
    d = directory_module.parse(data)
    text = page.render_board(_board({"z_alder_01": 1}, d), d)
    assert "<script>" not in text and "&lt;script&gt;" in text and "East &lt;b&gt;desk&lt;/b&gt;" in text
    assert "&quot;Cross&quot; &amp;" in text


def test_a_zone_page():
    d = directory()
    day = history.Day(dt.date(2026, 1, 15), [history.Snapshot(at(15, 5, 0), {"z_birch_02": 2}),
                                             history.Snapshot(at(15, 5, 30), {"z_birch_02": 4})])
    board = _board({"z_birch_02": 4, "z_alder_02": 6}, d, today=day)
    zone = d.zone("z_birch_02")
    text = page.render_zone(board.row("z_birch_02"), zone, d.desk("west"), day.series("z_birch_02"), [])
    assert "<h1>z_birch_02 Birch End</h1>" in text
    assert "bridge works &lt;closed&gt;" in text and "Paused until" in text and "West desk" in text
    assert "05:00Z" in text and 'style="width:240px"' in text and 'style="width:120px"' in text


def test_a_zone_page_without_snapshots_or_entry():
    board = _board({"z_elm_03": 4})
    text = page.render_zone(board.row("z_elm_03"), None, None, [], [])
    assert "not in the zone directory" in text and "No snapshots yet today" in text


def test_error_page():
    text = page.render_error(404, "no zone <z>")
    assert "<h1>404</h1>" in text and "no zone &lt;z&gt;" in text
