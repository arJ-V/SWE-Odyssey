"""The board's HTTP API (consumers/ops_board/api.py): routes, errors, ETags, HEAD, the cache, the CSV,
the history, health, the snapshot recorder, and one real server on a free port."""

import csv
import io
import json
import threading
import urllib.error
import urllib.request

import pytest

from consumers.ops_board import api, history
from featurely import config
from featurely.errors import UsageError
from tests.ops_board_fakes import ZoneClient, at, conf, directory

ORDERS = {"z_alder_01": 21, "z_alder_02": 9, "z_birch_01": 3, "z_elm_03": 2}


class Timer:
    def __init__(self) -> None:
        self.now = 100.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture()
def cfg(tmp_path, monkeypatch):
    monkeypatch.setenv("FEATURELY_HOME", str(tmp_path))
    monkeypatch.setenv("FEATURELY_NOW", "2026-01-15T06:00:00Z")
    return config.load()


@pytest.fixture()
def service(cfg):
    return api.BoardService(cfg, conf(), directory(), client=ZoneClient(ORDERS), timer=Timer())


def _get(service, target, **headers):
    return service.respond("GET", target, headers)


def _json(response):
    assert response.content_type == "application/json", response.content_type
    return json.loads(response.body)


def test_board(service):
    response = _get(service, "/v1/board")
    data = _json(response)
    assert response.status == 200 and data["zones"] == {**ORDERS, "z_birch_02": 0}
    assert data["at"] == "2026-01-15T06:00:00Z" and data["unlisted"] == ["z_elm_03"]
    assert [d["key"] for d in data["desks"]] == ["", "east", "west"]


def test_board_filters(service):
    assert list(_json(_get(service, "/v1/board?desk=east"))["zones"]) == ["z_alder_01", "z_alder_02"]
    assert list(_json(_get(service, "/v1/board?level=busy"))["zones"]) == ["z_alder_01"]
    assert list(_json(_get(service, "/v1/board?area=elm"))["zones"]) == ["z_elm_03"]
    assert _get(service, "/v1/board?level=frantic").status == 400
    assert _get(service, "/v1/board?desk=south").status == 404
    assert _get(service, "/v1/board?area=pine").status == 404
    bad = _get(service, "/v1/board?zone=z_alder_01")
    assert bad.status == 400 and "unknown parameter(s) zone; this takes area, desk, level" in _json(bad)["error"]


def test_board_csv(service):
    response = _get(service, "/v1/board.csv?desk=east")
    assert response.status == 200 and response.content_type.startswith("text/csv")
    rows = list(csv.DictReader(io.StringIO(response.body.decode())))
    assert [(r["zone"], r["orders"], r["level"]) for r in rows] == [("z_alder_01", "21", "busy"),
                                                                  ("z_alder_02", "9", "watch")]


def test_zones_desks_and_one_zone(service):
    assert [z["id"] for z in _json(_get(service, "/v1/zones"))["zones"]][:2] == ["z_alder_01", "z_alder_02"]
    desks = {d["id"]: d for d in _json(_get(service, "/v1/desks"))["desks"]}
    assert desks["east"]["totals"]["orders"] == 30 and desks["east"]["channel"] == "#fixture-east"
    zone = _json(_get(service, "/v1/zones/z_alder_02"))
    assert zone["row"]["level"] == "watch" and zone["directory"]["busy_at"] == 12
    assert [n["zone"] for n in zone["neighbours"]] == ["z_alder_01", "z_birch_01"]
    assert _json(_get(service, "/v1/zones/z_elm_03"))["directory"] is None
    gone = _get(service, "/v1/zones/z_cedar_01")
    assert gone.status == 404 and "is retired" in _json(gone)["error"]
    later = _get(service, "/v1/zones/z_cedar_02")
    assert later.status == 404 and "does not run today" in _json(later)["error"]
    assert _get(service, "/v1/zones/z_pine_01").status == 404


def test_pages(service):
    response = _get(service, "/")
    text = response.body.decode()
    assert response.status == 200 and response.content_type.startswith("text/html")
    assert '<meta http-equiv="refresh" content="30">' in text and "Not in the zone directory" in text
    east = _get(service, "/?desk=east").body.decode()
    assert "Alder Cross" in east and "Birch Hollow" not in east
    zone = _get(service, "/zones/z_alder_01").body.decode()
    assert "Alder Cross" in zone and "Neighbours" in zone
    missing = _get(service, "/zones/z_pine_01")
    assert missing.status == 404 and missing.content_type.startswith("text/html")
    assert _get(service, "/?desk=south").status == 404


def test_unknown_paths_and_methods(service):
    assert _get(service, "/v1/nothing").status == 404
    response = service.respond("POST", "/v1/board")
    assert response.status == 405 and response.headers["Allow"] == "GET, HEAD"


def test_etag_and_not_modified(service):
    first = _get(service, "/v1/board")
    tag = first.headers["ETag"]
    assert first.headers["Cache-Control"] == "max-age=30"
    again = _get(service, "/v1/board", **{"If-None-Match": tag})
    assert again.status == 304 and again.body == b""
    assert _get(service, "/v1/board", **{"If-None-Match": '"other"'}).status == 200


def test_head_has_the_length_and_no_body(service):
    response = service.respond("HEAD", "/v1/board")
    assert response.status == 200 and response.body == b""
    assert int(response.headers["Content-Length"]) == len(_get(service, "/v1/board").body)


def test_the_board_is_cached_for_cache_seconds(service):
    _get(service, "/v1/board")
    _get(service, "/")
    assert service.reads == 1
    service.timer.now += 9.9
    _get(service, "/v1/zones/z_alder_01")
    assert service.reads == 1
    service.timer.now += 0.2
    _get(service, "/v1/board")
    assert service.reads == 2
    service.board(fresh=True)
    assert service.reads == 3


def test_history_endpoint(service, cfg):
    history.record(cfg, {"z_alder_01": 4}, at(15, 5, 0))
    history.record(cfg, {"z_alder_01": 8}, at(15, 5, 30))
    data = _json(_get(service, "/v1/history"))
    assert data["day"] == "2026-01-15" and len(data["snapshots"]) == 2
    series = _json(_get(service, "/v1/history?zone=z_alder_01&day=2026-01-15"))["series"]
    assert series == [{"at": "2026-01-15T05:00:00Z", "orders": 4}, {"at": "2026-01-15T05:30:00Z", "orders": 8}]
    assert _json(_get(service, "/v1/history?day=2026-01-14"))["snapshots"] == []
    assert _get(service, "/v1/history?day=monday").status == 400
    assert _json(_get(service, "/v1/zones/z_alder_01"))["today"][-1] == {"at": "2026-01-15T05:30:00Z", "orders": 8}
    assert _json(_get(service, "/v1/board"))["rows"][0]["recent_pace"] == 17.0


def test_directory_problems_and_health(service):
    assert _json(_get(service, "/v1/directory/problems")) == {"problems": []}
    health = _json(_get(service, "/healthz"))
    assert health["ok"] is True and health["zones"] == 5 and health["directory_problems"] == 0


def test_health_and_board_when_the_store_fails(cfg):
    class Broken(ZoneClient):
        def entities(self, view):
            raise UsageError("the online store refused the store's user")

    service = api.BoardService(cfg, conf(), directory(), client=Broken({}), timer=Timer())
    health = _get(service, "/healthz")
    assert health.status == 503 and _json(health)["ok"] is False
    board = _get(service, "/v1/board")
    assert board.status == 503 and "the board cannot be read" in _json(board)["error"]


def test_the_recorder(service, cfg):
    recorder = api.Recorder(service, conf().snapshot_every, log=lambda line: None)
    written = recorder.once()
    assert written is not None and written.zones["z_alder_01"] == 21
    assert recorder.once() is None                              # the same instant
    assert history.read_day(cfg, at(15).date()).snapshots[0].zones == {**ORDERS, "z_birch_02": 0}


def test_the_recorder_prunes_old_days(service, cfg):
    for d in (5, 10, 14):
        history.record(cfg, {"z_alder_01": 1}, at(d, 12, 0))
    logged = []
    api.Recorder(service, conf().snapshot_every, log=logged.append).once()
    assert [d.day for d in history.days(cfg)] == [14, 15]
    assert logged == ["ops_board: pruned 2 history file(s)"]


def test_the_recorder_loop_logs_failures_and_stops(cfg):
    class Broken(ZoneClient):
        def entities(self, view):
            raise UsageError("down")

    logged = []
    service = api.BoardService(cfg, conf(), directory(), client=Broken({}), timer=Timer())
    recorder = api.Recorder(service, conf().snapshot_every, log=logged.append)
    recorder.stop.set()
    recorder.run()
    assert logged == []                          # stopped before the first pass
    recorder.stop.clear()
    thread = threading.Thread(target=recorder.run)
    thread.start()
    recorder.stop.set()
    thread.join(5)
    assert not thread.is_alive() and logged and "snapshot failed: UsageError: down" in logged[0]


def test_a_real_server(service):
    server = api.make_server(service, "127.0.0.1", 0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        base = f"http://127.0.0.1:{server.server_address[1]}"
        with urllib.request.urlopen(base + "/v1/board?desk=east", timeout=10) as response:
            assert response.status == 200 and response.headers["Content-Type"] == "application/json"
            assert json.loads(response.read())["zones"] == {"z_alder_01": 21, "z_alder_02": 9}
        with pytest.raises(urllib.error.HTTPError) as caught:
            urllib.request.urlopen(urllib.request.Request(base + "/v1/board", method="DELETE"), timeout=10)
        assert caught.value.code == 405
        with pytest.raises(urllib.error.HTTPError) as caught:
            urllib.request.urlopen(base + "/v1/nowhere", timeout=10)
        assert caught.value.code == 404 and json.loads(caught.value.read())["status"] == 404
    finally:
        server.shutdown()
        server.server_close()
