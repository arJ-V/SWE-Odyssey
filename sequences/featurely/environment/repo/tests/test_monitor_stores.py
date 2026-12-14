"""The checks over the online store (ADR 0001, 0003, 0007, 0009): `online` at each batch version's slot,
and `counters` for a streaming version against the landing area, on fixture stores."""

import json

import pytest

from featurely import clock, config, registry
from featurely.monitor import context, counters, lockfile, online, scan, spec
from featurely.online import keys
from monitor_fakes import BASKET, SESSIONS, ZONES, FakeRedis, add_run, day, ids, land, load_online, order

RUN = {e: 4 for e in ids(1, 10)}


@pytest.fixture()
def cfg(tmp_path, monkeypatch):
    monkeypatch.setenv("FEATURELY_HOME", str(tmp_path))
    monkeypatch.setenv("FEATURELY_LANDING", str(tmp_path / "landing"))
    monkeypatch.setenv("FEATURELY_NOW", "2026-01-10T06:00:00Z")
    cfg = config.load()
    cfg._redis = FakeRedis()
    add_run(cfg, SESSIONS, day(9), {e: 2 for e in ids(1, 12)})
    add_run(cfg, SESSIONS, day(10), RUN)
    return cfg


def _ctx(cfg, refs, at=None):
    return context.make(cfg, at=at or day(10, 6), refs=refs, spec=spec.parse({}))


def _online(cfg, refs=(SESSIONS,), at=None):
    return {m.metric: m for m in online.measure(_ctx(cfg, list(refs), at)) if m.ref == refs[0]}


# --- online -----------------------------------------------------------------------------------------

def test_a_store_holding_exactly_the_run_in_force(cfg):
    load_online(cfg.redis(), SESSIONS, day(10), RUN)
    found = _online(cfg)
    assert {k: m.value for k, m in found.items()} == {
        "holders": 10, "run_rows": 10, "not_loaded": 0, "wrong_cutoff": 0, "missing_rate": 0.0,
        "not_in_run": 0, "past_ttl": 0}


def test_what_the_slots_hold_that_the_run_in_force_does_not(cfg):
    r = cfg.redis()
    load_online(r, SESSIONS, day(10), {e: 4 for e in ids(1, 8)})        # d_0009 and d_0010 not loaded ...
    load_online(r, SESSIONS, day(9), {"d_0010": 2})                     # ... d_0010 left at yesterday's run
    load_online(r, SESSIONS, day(7), {"d_0011": 1, "d_0012": 1})        # holders the run does not have
    found = _online(cfg)
    assert found["run_rows"].value == 10 and found["holders"].value == 11
    assert found["not_loaded"].value == 1
    assert found["wrong_cutoff"].value == 1
    assert found["missing_rate"].value == 0.1
    assert found["not_in_run"].value == 2
    assert found["past_ttl"].value == 2, "cutoff 7 Jan + 48h is before 10 Jan 06:00"
    state = online.states(_ctx(cfg, [SESSIONS]))[0][1]
    assert state.examples("not_loaded", 5) == ["d_0009"]
    assert state.examples("wrong_cutoff", 5) == ["d_0010"]
    assert state.examples("not_in_run", 1) == ["d_0011"]


def test_an_explicit_missing_counts_as_held_and_missing(cfg):
    load_online(cfg.redis(), SESSIONS, day(10), {**RUN, "d_0001": None})
    found = _online(cfg)
    assert found["not_loaded"].value == 0 and found["missing_rate"].value == 0.1


def test_no_run_in_force_makes_every_holder_one_not_in_it(cfg):
    load_online(cfg.redis(), SESSIONS, day(10), RUN)
    found = _online(cfg, at=day(12, 1))
    assert found["run_rows"].value is None and "no run in force" in found["not_loaded"].note
    assert found["not_in_run"].value == 10 and found["past_ttl"].value == 10


def test_versions_sharing_a_view_are_read_at_their_own_field(cfg):
    add_run(cfg, BASKET, day(10), {"d_0001": 1200.5})
    r = cfg.redis()
    load_online(r, SESSIONS, day(10), RUN)
    load_online(r, BASKET, day(10), {"d_0001": 1200.5})
    found = {(m.ref, m.metric): m.value for m in online.measure(_ctx(cfg, [SESSIONS, BASKET]))}
    assert found[(BASKET, "holders")] == 1 and found[(BASKET, "not_in_run")] == 0
    assert found[(SESSIONS, "holders")] == 10
    assert sum(1 for p in r.scans if p) == len(keys.view_patterns("customer_core")), "one scan of the view"


def test_reads_go_to_the_slot_the_lock_records(cfg):
    load_online(cfg.redis(), SESSIONS, day(10), RUN)
    record = lockfile.load(cfg.repo).record(SESSIONS)
    key, field = record.slot.value_at("d_0001")
    assert (key, field) == (keys.online_key("customer_core", "d_0001"), keys.value_field("customer_sessions_30d"))
    moved = lockfile.Slot(value=("elsewhere:{entity}", record.slot.value[1]), cutoff=record.slot.cutoff)
    ctx = _ctx(cfg, [SESSIONS])
    ctx.lock.records[SESSIONS] = lockfile.Record(SESSIONS, record.sha256, moved, record.published_at, 1)
    found = {m.metric: m for m in online.measure(ctx)}
    assert found["not_loaded"].value == 10, "readers at the lock's slot find nothing"
    assert found["holders"].value == 0 and "not at the slot" in found["holders"].note


def test_scan_limit_marks_the_scan_truncated(cfg):
    load_online(cfg.redis(), SESSIONS, day(10), RUN)
    found = scan.scan_view(cfg.redis(), "customer_core", limit=3)
    assert len(found.values) == 3 and found.truncated


# --- counters -----------------------------------------------------------------------------------------

def _built(r, ref, record=None, **change):
    data = {"sha256": record.sha256, "slot": record.slot.as_dict()} if record else {}
    data.update(change)
    r.set(keys.state_key("built", ref), json.dumps(data, sort_keys=True))


@pytest.fixture()
def landed(cfg):
    landing = cfg.landing
    land(landing, "orders", "orders-a", 1, day(10, 4), [order("e1", "z_dock_01", day(10, 3))])
    land(landing, "orders", "orders-b", 2, day(10, 5), [order("e2", "z_dock_01", day(10, 4))])
    land(landing, "orders", "orders-c", 3, day(10, 5, 50), [order("e3", "z_dock_02", day(10, 5))])
    land(landing, "orders", "orders-d", 4, day(10, 7), [order("e4", "z_dock_02", day(10, 6, 30))])
    r = cfg.redis()
    record = lockfile.load(cfg.repo).record(ZONES)
    _built(r, ZONES, record)
    r.set(keys.state_key("key_format"), str(keys.KEY_FORMAT))
    version = registry.load().version(ZONES)
    today = clock.utc_day(clock.to_ms(day(10)))
    for zone, count in (("z_dock_01", 2), ("z_dock_03", 1)):
        r.hset(keys.bucket_key(version.view, zone, version.version),
               keys.counter_field(version.name, today, "count"), count)
    r.hset(keys.bucket_key(version.view, "z_dock_04", version.version),
           keys.counter_field(version.name, "20260109", "count"), 5)
    return cfg


def _counters(cfg):
    return {(m.ref, m.metric): m for m in counters.measure(_ctx(cfg, [ZONES]))}


def test_a_consumer_behind_the_manifest(landed):
    r = landed.redis()
    r.set(keys.state_key("cursor", "orders"), 1)
    r.sadd(keys.state_key("applied", "orders"), "orders-a")
    found = _counters(landed)
    assert found[(ZONES, "lines_behind")].value == 2, "the line landing at 07:00 has not landed at 06:00"
    assert found[(ZONES, "oldest_waiting_minutes")].value == 60.0
    assert found[(ZONES, "unapplied_batches")].value == 0
    assert "orders 1/4" in found[(ZONES, "lines_behind")].note


def test_a_consumer_caught_up(landed):
    r = landed.redis()
    r.set(keys.state_key("cursor", "orders"), 3)
    r.sadd(keys.state_key("applied", "orders"), "orders-a", "orders-b", "orders-c")
    found = _counters(landed)
    assert found[(ZONES, "lines_behind")].value == 0 and found[(ZONES, "oldest_waiting_minutes")].value == 0.0


def test_batches_passed_without_being_applied(landed):
    r = landed.redis()
    r.set(keys.state_key("cursor", "orders"), 3)
    r.sadd(keys.state_key("applied", "orders"), "orders-a")
    found = _counters(landed)
    assert found[(ZONES, "unapplied_batches")].value == 2
    assert "orders:orders-b" in found[(ZONES, "unapplied_batches")].note


def test_counters_built_under_the_lock_and_otherwise(landed):
    r = landed.redis()
    record = lockfile.load(landed.repo).record(ZONES)
    assert _counters(landed)[(ZONES, "built_off_lock")].value == 0
    _built(r, ZONES, record, sha256="f" * 64)
    found = _counters(landed)[(ZONES, "built_off_lock")]
    assert found.value == 1 and "ffffffffffff" in found.note
    _built(r, ZONES, record, slot={"counters": ["elsewhere:{entity}", "x"]})
    assert "another slot" in _counters(landed)[(ZONES, "built_off_lock")].note
    r.data.pop(keys.state_key("built", ZONES).encode())
    assert _counters(landed)[(ZONES, "built_off_lock")].note == "no build record"


def test_entities_with_a_counter_today(landed):
    assert _counters(landed)[(ZONES, "entities_today")].value == 2


def test_the_key_format(landed):
    r = landed.redis()
    assert _counters(landed)[(None, "key_format_off")].value == 0
    r.set(keys.state_key("key_format"), "0")
    found = _counters(landed)[(None, "key_format_off")]
    assert found.value == 1 and found.note == f"store 0, encoder {keys.KEY_FORMAT}"
    r.data.pop(keys.state_key("key_format").encode())
    assert _counters(landed)[(None, "key_format_off")].value is None


def test_a_handler_that_does_not_load_is_reported(landed, monkeypatch):
    def broken(version):
        raise ImportError("no module")
    monkeypatch.setattr(counters.consumer, "load_handler", broken)
    found = _counters(landed)
    assert found[(ZONES, "lines_behind")].value is None and "does not load" in found[(ZONES, "lines_behind")].note
