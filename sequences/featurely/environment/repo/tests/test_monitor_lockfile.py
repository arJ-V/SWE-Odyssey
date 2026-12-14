"""The lock as the monitor reads it (ADR 0001): the latest record of each entry, and slots filled in."""

import pytest

from featurely import registry
from featurely.errors import UsageError
from featurely.monitor import lockfile
from featurely.online import keys

LOCK = {"versions": {
    "a_feature@1": {"sha256": "aa", "published_at": "2025-01-01T00:00:00Z", "amendments": [],
                    "slot": {"value": ["k:{entity}", "a_feature"], "cutoff": ["k:{entity}", "c"]}},
    "a_feature@2": {"sha256": "bb", "published_at": "2025-02-01T00:00:00Z",
                    "slot": {"value": ["k:{entity}", "a_feature"], "cutoff": ["k:{entity}", "c"]},
                    "amendments": [{"sha256": "cc", "slot": {"value": ["v:{entity}", "a_feature"],
                                                             "cutoff": ["t:{entity}", "c"]},
                                    "reason": "fix", "at": "2025-03-01T00:00:00Z"}]},
    "counts@1": {"sha256": "dd", "published_at": "2025-01-01T00:00:00Z",
                 "slot": {"counters": ["s:{entity}", "counts|{day}|{input}"]}},
    "offline_only@1": {"sha256": "ee", "published_at": "2025-01-01T00:00:00Z", "slot": None},
}}


def test_the_latest_record_is_authoritative():
    lock = lockfile.parse(LOCK)
    first, amended = lock.record("a_feature@1"), lock.record("a_feature@2")
    assert first.sha256 == "aa" and not first.amended
    assert amended.sha256 == "cc" and amended.amended and amended.reason == "fix"
    assert amended.slot.value_at("x") == ("v:x", "a_feature") and amended.slot.cutoff_at("x") == ("t:x", "c")
    assert not amended.slot.same_hash() and first.slot.same_hash()
    assert lock.slot("offline_only@1") is None and lock.get("missing@1") is None
    with pytest.raises(UsageError, match="not published"):
        lock.record("missing@1")


def test_slots_fill_entity_day_and_input():
    slot = lockfile.parse(LOCK).slot("counts@1")
    assert slot.kind == "streaming"
    assert slot.counters_at("z_dock_01", "20260110", "count") == ("s:z_dock_01", "counts|20260110|count")
    with pytest.raises(UsageError):
        slot.value_at("x")
    assert slot.as_dict() == {"counters": ["s:{entity}", "counts|{day}|{input}"]}


def test_a_slot_that_is_not_pairs_is_refused():
    with pytest.raises(UsageError, match="pair"):
        lockfile.parse({"versions": {"x@1": {"sha256": "a", "slot": {"value": ["only-a-key"]}}}})


def test_the_repositorys_lock_gives_what_the_encoder_builds():
    reg = registry.load()
    lock = lockfile.load(reg.repo)
    for version in reg.online():
        slot = lock.slot(version.ref)
        spec = {"name": version.name, "version": version.version, "view": version.view, "mode": version.mode,
                "online": True}
        assert slot.as_dict() == keys.slot(spec), version.ref
