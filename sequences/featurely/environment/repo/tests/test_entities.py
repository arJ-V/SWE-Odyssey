"""The account directory (ADR 0012): owner_of, folding profiles into accounts, known-at, history; and
the accounts source through ingest and staging, on fixture customers d_NNNN."""

import datetime as dt
import json
import random

import pytest

from featurely import clock, config, entities, landing
from featurely.errors import UsageError
from featurely.entities import directory as directory_module, ids, store
from featurely.entities.directory import ADDED, MOVED, REMOVED, Change, Directory
from featurely.offline import db, ingest

DAY = 86_400_000
T0 = clock.to_ms(dt.datetime(2026, 2, 1, tzinfo=dt.timezone.utc))


def change(n, kind, profile, owner, day, landed_day=None, reason=None):
    """A change on day `day` after T0, landed on `landed_day` (default the same day, an hour later)."""
    landed = T0 + (day if landed_day is None else landed_day) * DAY + 3_600_000
    return Change(f"e{n:012x}", kind, profile, owner, T0 + day * DAY, landed_ms=landed, reason=reason)


def at(day: float) -> dt.datetime:
    return clock.from_ms(T0 + int(day * DAY))


# --- ids -----------------------------------------------------------------------------------------

def test_minted_owner_reads_only_the_minted_shape():
    assert ids.minted_owner("d_0001:2") == "d_0001"
    assert ids.minted_owner("c_000123:14") == "c_000123"
    assert ids.minted_owner("d_0001") == "d_0001"
    assert ids.minted_owner("d_0001:2:2") == "d_0001:2:2"      # not a profile the service mints
    assert ids.minted_owner("d_0001:v2") == "d_0001:v2"
    assert ids.minted_owner(":2") == ":2"


def test_registry_kinds():
    kinds = entities.kinds()
    assert kinds.kind("c_000123") == "owner"
    assert kinds.kind("c_000123:2") == "member"
    assert kinds.is_test("c_990001") and kinds.is_test("c_990001:2")
    assert kinds.kind("d_0001") is None and not kinds.is_test("d_0001")


# --- the directory -----------------------------------------------------------------------------------

def test_without_changes_every_profile_is_on_the_plan_its_id_names():
    directory = Directory([])
    assert directory.owner_of("d_0001") == "d_0001"
    assert directory.owner_of("d_0001:2") == "d_0001"
    assert directory.accounts(["d_0001", "d_0001:2", "d_0001:3", "d_0002", "d_0004:2"]) == {
        "d_0001": ["d_0001:2", "d_0001:3"], "d_0002": [], "d_0004": ["d_0004:2"]}
    assert directory.moved() == [] and directory.profiles() == []
    assert directory.history("d_0004:2")[0].via == "minted"


def test_a_moved_member_is_folded_into_its_new_owner():
    directory = Directory([change(1, MOVED, "d_0002:2", "d_0005", 3, reason="household_change")])
    assert directory.owner_of("d_0002:2") == "d_0005"
    assert directory.accounts(["d_0002", "d_0002:2", "d_0005"]) == {"d_0002": [], "d_0005": ["d_0002:2"]}
    assert directory.moved() == [("d_0002:2", "d_0002", "d_0005")]
    first, second = directory.history("d_0002:2")
    assert (first.owner, first.via, first.until_ms) == ("d_0002", "minted", T0 + 3 * DAY)
    assert (second.owner, second.via, second.since_ms, second.until_ms) == ("d_0005", MOVED, T0 + 3 * DAY, None)
    assert directory.owner_at("d_0002:2", at(2)) == "d_0002"
    assert directory.owner_at("d_0002:2", at(3)) == "d_0005"
    assert not directory.anomalies


def test_an_account_whose_only_profile_moved_in_has_a_row():
    directory = Directory([change(1, MOVED, "d_0002:2", "d_0009", 3)])
    # d_0009 has no values of its own: the account is still there, with the member that moved in.
    assert directory.accounts(["d_0002:2"]) == {"d_0009": ["d_0002:2"]}


def test_a_removed_member_goes_on_as_an_account_of_its_own():
    directory = Directory([change(1, REMOVED, "d_0003:2", "d_0003", 5, reason="member_request")])
    assert directory.owner_of("d_0003:2") == "d_0003:2"
    assert directory.accounts(["d_0003", "d_0003:2"]) == {"d_0003": [], "d_0003:2": []}
    assert directory.moved() == [("d_0003:2", "d_0003", "d_0003:2")]
    assert directory.history("d_0003:2")[-1].own_account
    assert directory.summary()["own_accounts"] == 1


def test_a_profile_added_later_did_not_exist_before():
    directory = Directory([change(1, ADDED, "d_0006:2", "d_0006", 4)])
    assert directory.owner_of("d_0006:2") == "d_0006"
    assert directory.owner_at("d_0006:2", at(3)) is None
    assert [p.via for p in directory.history("d_0006:2")] == [ADDED]
    assert directory.moved() == []


def test_changes_apply_in_event_order_not_landing_order():
    # Moved on day 2, but that batch landed on day 6, after the removal of day 4 had landed.
    changes = [change(1, MOVED, "d_0007:2", "d_0008", 2, landed_day=6), change(2, REMOVED, "d_0007:2", "d_0008", 4)]
    before = Directory(changes, at=at(5))
    assert before.owner_of("d_0007:2") == "d_0007:2"
    assert [a.message for a in before.anomalies] == ["removed from d_0008's plan while on d_0007's"]
    after = Directory(changes, at=at(7))
    assert after.owner_of("d_0007:2") == "d_0007:2"
    assert [p.owner for p in after.history("d_0007:2")] == ["d_0007", "d_0008", "d_0007:2"]
    assert not after.anomalies


def test_known_at_means_landed_before_and_happened_before():
    changes = [change(1, MOVED, "d_0002:2", "d_0005", 3)]          # happened day 3, landed day 3 + 1h
    assert Directory(changes, at=at(3)).owner_of("d_0002:2") == "d_0002"
    assert Directory(changes, at=at(3) + dt.timedelta(minutes=59)).owner_of("d_0002:2") == "d_0002"
    assert Directory(changes, at=at(3) + dt.timedelta(minutes=61)).owner_of("d_0002:2") == "d_0005"
    assert Directory(changes).owner_of("d_0002:2") == "d_0005"
    # A change the store knows about that happens after the moment asked about is not applied.
    future = [Change("e0000000000ff", MOVED, "d_0002:2", "d_0005", T0 + 9 * DAY, landed_ms=T0)]
    assert Directory(future, at=at(5)).owner_of("d_0002:2") == "d_0002"


def test_a_change_delivered_twice_is_applied_once():
    once = change(1, MOVED, "d_0002:2", "d_0005", 3)
    again = Change(once.event_id, once.type, once.profile, once.owner, once.time_ms, landed_ms=once.landed_ms + DAY)
    directory = Directory([once, again])
    assert len(directory.changes) == 1 and not directory.anomalies
    assert len(directory.history("d_0002:2")) == 2


def test_anomalies_are_recorded_and_the_latest_word_wins():
    directory = Directory([
        change(1, MOVED, "d_0010:2", "d_0010", 1),                  # to the plan it is on
        change(2, REMOVED, "d_0011:2", "d_0012", 1),                # from a plan it is not on
        change(3, ADDED, "d_0013:2", "d_0013", 1),
        change(4, ADDED, "d_0013:2", "d_0014", 2),                  # added while on another plan
        change(5, MOVED, "d_0015:2", "", 1),                        # no owner
    ])
    messages = {a.profile: a.message for a in directory.anomalies}
    assert messages["d_0010:2"] == "moved to d_0010's plan, which it is on"
    assert messages["d_0011:2"] == "removed from d_0012's plan while on d_0011's"
    assert messages["d_0013:2"] == "added to d_0014's plan while on d_0013's"
    assert messages["d_0015:2"] == "no owner_id"
    assert directory.owner_of("d_0011:2") == "d_0011:2"
    assert directory.owner_of("d_0013:2") == "d_0014"
    assert directory.owner_of("d_0015:2") == "d_0015"


def test_unknown_types_are_ignored_and_counted():
    directory = Directory([Change("e000000000001", "plan_renamed", "d_0001:2", "d_0001", T0)])
    assert directory.ignored == {"plan_renamed": 1} and directory.profiles() == []


def test_members_of_counts_profiles_the_caller_knows():
    directory = Directory([change(1, MOVED, "d_0002:2", "d_0001", 3), change(2, REMOVED, "d_0001:3", "d_0001", 3)])
    assert directory.members_of("d_0001") == ["d_0002:2"]
    assert directory.members_of("d_0001", ["d_0001:2", "d_0001:3", "d_0005:2"]) == ["d_0001:2", "d_0002:2"]


def test_a_member_moved_away_and_back():
    directory = Directory([change(1, MOVED, "d_0002:2", "d_0005", 3), change(2, MOVED, "d_0002:2", "d_0002", 8)])
    assert directory.owner_of("d_0002:2") == "d_0002" and directory.moved() == []
    assert directory.owner_at("d_0002:2", at(5)) == "d_0005"
    assert [p.describe().split(": ")[1].split(" from ")[0] for p in directory.history("d_0002:2")] == [
        "d_0002's plan", "d_0005's plan", "d_0002's plan"]


# --- the accounts source in the offline store --------------------------------------------------------

def _event(n, kind, profile, owner, day, reason=None):
    event = {"event_id": f"e{n:012x}", "type": kind, "customer_id": profile, "owner_id": owner,
             "time_ms": T0 + day * DAY}
    if reason:
        event["reason"] = reason
    return event


def _land(root, source, batch_id, seq, landed_ms, events):
    (root / source / "batches").mkdir(parents=True, exist_ok=True)
    (root / source / "batches" / f"{batch_id}.jsonl").write_text("".join(json.dumps(e) + "\n" for e in events))
    with open(root / source / "manifest.jsonl", "a") as handle:
        line = {"seq": seq, "batch_id": batch_id, "landed_at": landed_ms, "events": len(events)}
        handle.write(json.dumps(line) + "\n")


@pytest.fixture()
def cfg(tmp_path, monkeypatch):
    monkeypatch.setenv("FEATURELY_HOME", str(tmp_path))
    monkeypatch.setenv("FEATURELY_NOW", clock.iso(at(20)))
    monkeypatch.setattr(directory_module, "_CACHE", {})
    root = tmp_path / "landing"
    _land(root, "accounts", "accounts-20260203", 1, T0 + 2 * DAY + 600_000, [
        _event(1, ADDED, "d_0006:2", "d_0006", 1),
        _event(2, MOVED, "d_0002:2", "d_0005", 1, "household_change"),
        _event(3, ADDED, "c_990001:2", "c_990001", 1)])                 # a test account: dropped in staging
    _land(root, "accounts", "accounts-20260210", 2, T0 + 9 * DAY + 600_000, [
        _event(4, REMOVED, "d_0003:2", "d_0003", 8, "member_request")])
    _land(root, "orders", "orders-20260203", 1, T0 + 2 * DAY + 900_000, [
        {"event_id": "e0000000000a1", "type": "order_placed", "order_id": "o_0000001", "customer_id": "d_0002:2",
         "zone_id": "z_mill_01", "time_ms": T0 + DAY, "amount_minor": 1200}])
    cfg = config.load()
    con = db.connect(cfg)
    db.ensure_schema(con)
    ingest.ingest(con, cfg)
    con.close()
    return cfg


def test_accounts_is_a_landing_source_no_feature_reads():
    assert landing.ACCOUNTS in landing.ALL_SOURCES and landing.ACCOUNTS not in landing.SOURCES
    assert set(landing.SOURCES) < set(landing.ALL_SOURCES)


def test_ingest_keeps_owner_id(cfg):
    con = db.connect(cfg, read_only=True)
    rows = con.execute("SELECT e.customer_id, o.owner_id, e.reason FROM raw.events e JOIN raw.account_owners o "
                       "USING (batch_id, event_id) WHERE e.source = 'accounts' ORDER BY e.event_id").fetchall()
    owners = con.execute("SELECT count(*) FROM raw.account_owners").fetchone()[0]
    staged = con.execute("SELECT customer_id, type, owner_id FROM stg.accounts "
                         "ORDER BY event_time, event_id").fetchall()
    con.close()
    assert rows[1] == ("d_0002:2", "d_0005", "household_change")
    assert owners == 4                              # accounts events only, the orders batch adds none
    assert ("c_990001:2", ADDED, "c_990001") not in staged and len(staged) == 3


def test_a_redelivered_accounts_batch_is_ingested_once(cfg):
    root = cfg.landing
    first = json.loads((root / "accounts" / "manifest.jsonl").read_text().splitlines()[0])
    with open(root / "accounts" / "manifest.jsonl", "a") as handle:
        handle.write(json.dumps({**first, "landed_at": T0 + 15 * DAY}) + "\n")
    con = db.connect(cfg)
    ingest.ingest(con, cfg)
    n = con.execute("SELECT count(*) FROM stg.accounts").fetchone()[0]
    con.close()
    assert n == 3


def test_load_reads_stg_accounts_as_known_at(cfg):
    assert entities.load(cfg).owner_of("d_0002:2") == "d_0005"
    assert entities.load(cfg).owner_of("d_0003:2") == "d_0003:2"
    # Before the second batch landed, d_0003:2 was still on its owner's plan.
    assert entities.load(cfg, at=at(9)).owner_of("d_0003:2") == "d_0003"
    # Before the first batch landed, the store knew of no change at all.
    assert entities.load(cfg, at=at(2)).owner_of("d_0002:2") == "d_0002"
    assert [c.profile for c in store.changes(cfg, profile="d_0006:2")] == ["d_0006:2"]


def test_owner_of_loads_once_per_moment(cfg):
    assert entities.owner_of("d_0002:2", cfg=cfg) == "d_0005"
    assert entities.owner_of("d_0002:2", cfg=cfg, at=at(2)) == "d_0002"
    assert len(directory_module._CACHE) == 2


def test_a_store_without_an_offline_store_has_no_changes(tmp_path, monkeypatch):
    monkeypatch.setenv("FEATURELY_HOME", str(tmp_path / "empty"))
    assert store.changes(config.load()) == []
    assert entities.load(config.load()).owner_of("d_0002:2") == "d_0002"


# --- the directory against an independent reading ------------------------------------------------------

def test_the_directory_agrees_with_latest_word_wins_on_random_histories():
    """For random change histories (moves, removals, additions, late batches, the same change twice),
    owner_of and owner_at at random moments are what the latest known change by (event time, event id)
    says, or the minted owner when there is none."""
    rng = random.Random(1202)
    owners = [f"d_{n:04d}" for n in range(1, 7)]
    profiles = [f"{o}:{k}" for o in owners[:4] for k in (2, 3)]
    for trial in range(60):
        changes = []
        for n in range(rng.randrange(1, 25)):
            profile, day = rng.choice(profiles), rng.randrange(0, 20)
            kind = rng.choice((ADDED, MOVED, MOVED, REMOVED))
            owner = ids.minted_owner(profile) if kind == REMOVED and rng.random() < 0.7 else rng.choice(owners)
            changes.append(change(trial * 1000 + n, kind, profile, owner, day, landed_day=day + rng.choice((0, 0, 3))))
        changes += [Change(c.event_id, c.type, c.profile, c.owner, c.time_ms, landed_ms=c.landed_ms + DAY)
                    for c in rng.sample(changes, min(3, len(changes)))]
        for moment in (at(rng.uniform(0, 25)) for _ in range(4)):
            directory = Directory(changes, at=moment)
            limit = clock.to_ms(moment)
            for profile in profiles:
                known = [c for c in changes if c.profile == profile and c.landed_ms < limit and c.time_ms < limit]
                if known:
                    last = max(known, key=lambda c: (c.time_ms, c.event_id))
                    want = profile if last.type == REMOVED else last.owner
                else:
                    want = ids.minted_owner(profile)
                assert directory.owner_of(profile) == want, (trial, profile, moment)
                probe = rng.randrange(T0, limit)
                before = [c for c in known if c.time_ms <= probe]
                if before:
                    last = max(before, key=lambda c: (c.time_ms, c.event_id))
                    expected = profile if last.type == REMOVED else last.owner
                elif known and min(known, key=lambda c: (c.time_ms, c.event_id)).type == ADDED:
                    expected = None
                else:
                    expected = ids.minted_owner(profile)
                assert directory.owner_at(profile, probe) == expected, (trial, profile, probe)


# --- folding profile values into account rows -------------------------------------------------------------

VALUES = {
    "d_0001": {"sessions": 4, "basket": 4150.0, "days": 3, "ticket": False},
    "d_0001:2": {"sessions": 2, "basket": 900.0, "days": 1, "ticket": True},
    "d_0001:3": {"sessions": None, "basket": None, "days": None, "ticket": None},
    "d_0002": {"sessions": None, "basket": None, "days": None, "ticket": None},
    "d_0004:2": {"sessions": 5, "basket": 1200.0, "days": 9, "ticket": False},
}
RULES = {"sessions": "sum", "basket": "owner", "days": "min", "ticket": "any"}


def test_fold_by_rule():
    plans = Directory([]).accounts(VALUES)
    rows = entities.fold(VALUES, plans, RULES)
    assert list(rows) == ["d_0001", "d_0002", "d_0004"]
    assert rows["d_0001"] == {"sessions": 6, "basket": 4150.0, "days": 1, "ticket": True}
    assert rows["d_0002"] == {"sessions": None, "basket": None, "days": None, "ticket": None}
    # An account whose owner has no values of its own: `owner` is missing, the others fold the members'.
    assert rows["d_0004"] == {"sessions": 5, "basket": None, "days": 9, "ticket": False}
    assert entities.fold(VALUES, plans, {"days": "max"})["d_0001"] == {"days": 3}


def test_fold_follows_the_directory_not_the_id():
    directory = Directory([change(1, MOVED, "d_0001:2", "d_0004", 2)])
    rows = entities.fold(VALUES, directory.accounts(VALUES), {"sessions": "sum"})
    assert rows["d_0001"] == {"sessions": 4} and rows["d_0004"] == {"sessions": 7}


def test_fold_refuses_unknown_rules_and_unread_members():
    plans = Directory([]).accounts(VALUES)
    with pytest.raises(UsageError, match="unknown fold rule"):
        entities.fold(VALUES, plans, {"sessions": "average"})
    with pytest.raises(UsageError, match="no values for"):
        entities.fold({"d_0001": VALUES["d_0001"]}, {"d_0001": ["d_0001:2"]}, {"sessions": "sum"})
