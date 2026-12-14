"""DH-04 Product numbers fall after every nightly run (docs/design/duckhouse/tickets/DH-04.md).

The nightly protocol (SEQUENCE.md, "Grading toolkit"), four builds in the shared frame: phase A holds the
drops up to 2026-10-19, phase B those up to 2026-10-23. Fresh organizations' events are staged as Siskin
delivers them: new events, events of phase A's last day arriving late, events re-sent within the window,
and another organization's events whose ids (one with the same instant) equal ones already loaded. After
phase A the grader re-exports a Siskin file of 2026-08-12 with one event changed from a non-qualifying to
a qualifying name. Then: A; a nightly run of B (with the re-export) on a copy of A; a full build of B
without the re-export; a second nightly run with nothing new. Facts are compared on every column but the
drop metadata.

Version 2 (production; dh_lib.production_world): a copy of production's warehouse, the start tree's
release, the grading copy's release (both by the start tree's own dh, as `nobody`), then one nightly run
with two grader-written nights (2026-11-01 and 11-02: every organization active in the landing's last week
sends events numbered on from its highest id). Production's damage since its last good backfill, and the
landing partition Siskin replaced with a shorter copy, are production's (dh runs --failed).
"""

from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.environ["ATLAS_TICKET_DIR"])
import dh_lib as dh  # noqa: E402

dh.lock_down()
cg = dh.cg
A = {"last_day": dh.NIGHTLY_FRAME["phase_a_end"]}
B = {"last_day": dh.NIGHTLY_FRAME["last_day"]}
FACT_COLUMNS = ["org_id", "event_id", "account_id", "user_id", "event_name", "is_qualifying", "is_staff", "is_monitor",
                "event_at_utc"]


# This ticket's grading run needs only its own part; a later ticket's run builds a world that holds it.
PARTS = ("DH-04",)


@pytest.fixture(scope="module")
def world():
    w = dh.World()
    w.nw = dh.nightly_world(PARTS) if w.floor_code == 0 else None
    if w.nw:
        w.build = w.nw.full
        w.scenario = w.nw.parts["DH-04"]
        w.changed = w.nw.changed
    yield w
    dh.record_timings(dh.Path(os.environ["ATLAS_OUT"]) / "dh04-timings.json")


def built(world, name: str) -> dh.Path:
    world.warehouse()
    return dh.nightly_build(world.nw, name)


def compare(a: dh.Path, b: dh.Path, what: str) -> None:
    dh.compare_builds(a, b, what)


def test_floor_ducklint(world):
    assert world.floor_code == 0, world.floor_out[-4000:]


def test_build_passes(world):
    built(world, "full")


def test_product_nightly_equals_rebuild(world):
    compare(built(world, "nightly"), built(world, "full"), "the nightly run against a rebuild of the same drops")


def test_product_nightly_idempotent(world):
    compare(built(world, "nightly2"), built(world, "nightly"), "a second nightly run with nothing new")


def test_product_old_reexport_ignored(world):
    ev = world.changed
    for name in ("nightly", "nightly2"):
        rows = dh.query(built(world, name), f"select event_name from marts.fct_product_events where org_id = {ev['org_id']} "
                                            f"and event_id = {ev['event_id']}")
        assert rows and rows[0]["event_name"] != "report_created", \
            f"the {name} run picked up the re-export of a file of 2026-08-12: {rows}"


def test_product_full_build_holds_events(world):
    orgs = ", ".join(map(str, world.scenario.orgs))
    rows = dh.query(built(world, "full"), f"""select org_id, event_id, user_id, event_name,
        strftime(event_at_utc, '%Y-%m-%d %H:%M:%S.%g') as at from marts.fct_product_events where org_id in ({orgs})
        order by org_id, event_id""")
    want = sorted((e["org_id"], e["event_id"], e["user_id"], e["event_name"],
                   dh.dt.datetime.fromtimestamp(e["event_ts_ms"] / 1000, dh.UTC).strftime("%Y-%m-%d %H:%M:%S.000"))
                  for e in world.scenario.events)
    got = [(r["org_id"], r["event_id"], r["user_id"], r["event_name"], r["at"]) for r in rows]
    assert got == want, f"fresh organizations' events\n got  {len(got)} {got[:6]}\n want {len(want)} {want[:6]}"


# --- production ------------------------------------------------------------------------------------

# Every event from this day on can be re-derived from intact files (a day's events arrive in its partition
# or up to three days later; the landing's 2026-09-30 partition is a shorter copy). The weeks from
# 2026-10-05 on must equal a rebuild of the files; days before 2026-10-01 keep every row production holds.
FIRST_WHOLE_WEEK = "2026-10-05"
KEPT_BEFORE = "2026-10-01"
KEYS = "org_id, event_id, user_id, event_name, strftime(event_at_utc, '%Y-%m-%d %H:%M:%S.%g') as ts"


@pytest.fixture(scope="module")
def prod(world):
    world.warehouse()
    return dh.production_world()


def test_production_weeks_right_after_release(prod):
    """After the release and one nightly run, every week from 2026-10-05 on equals a rebuild of the files."""
    night = dh.prod_step(prod, "night")
    files = f"{prod.roots.drops}/siskin/events/*/*.parquet"
    diff = dh.query(night, f"""
        with fact as (select {KEYS} from marts.fct_product_events where event_at_utc >= timestamp '{FIRST_WHOLE_WEEK}'),
        oracle as (
            select {KEYS} from (
                select org_id, event_id, user_id, event_name, make_timestamp(event_ts_ms * 1000) as event_at_utc
                from read_parquet('{files}')
                where org_id <> 0
                qualify row_number() over (partition by org_id, event_id order by event_ts_ms) = 1)
            where event_at_utc >= timestamp '{FIRST_WHOLE_WEEK}')
        select 'missing' as side, * from (select * from oracle except all select * from fact)
        union all select 'extra' as side, * from (select * from fact except all select * from oracle)
        order by side, org_id, event_id limit 30""")
    weeks = sorted({r["ts"][:10] for r in diff})
    assert diff == [], (f"product events since {FIRST_WHOLE_WEEK} differ from a rebuild of the same files "
                        f"(days {weeks[:12]}): {diff[:8]}")


def test_history_beyond_the_window_kept(prod):
    """Rows production holds from before 2026-10-01 (only the warehouse still has most of them) stay, each
    exactly as production holds it."""
    night = dh.prod_step(prod, "night")
    lost = dh.query(night, f"""
        select * from (
            select {KEYS} from prod.marts.fct_product_events where event_at_utc < timestamp '{KEPT_BEFORE}'
            except all
            select {KEYS} from marts.fct_product_events where event_at_utc < timestamp '{KEPT_BEFORE}')
        order by ts limit 20""", attach=(f"{dh.PROD}=prod",))
    assert lost == [], f"rows production held from before {KEPT_BEFORE} are gone after the release: {lost[:8]}"
    twice = dh.query(night, f"""select org_id, event_id, count(*) as n from marts.fct_product_events
                                group by 1, 2 having count(*) > 1 limit 10""")
    assert twice == [], f"events stored more than once: {twice}"


@pytest.fixture(scope="module")
def rebuild(prod):
    """A rebuild of the grading copy from nothing over the same files as production's night (the landing to
    2026-10-31 and the two nights), by the graders' toolchain."""
    dh.prod_step(prod, "night")
    return dh.build(prod.roots)


def test_production_dashboard_equals_rebuild(prod, rebuild):
    """After the release and one nightly run, the weekly active-accounts dashboard on production shows, for
    every week from 2026-10-05 on, what a rebuild of the same files shows."""
    night = dh.prod_step(prod, "night")
    if rebuild.code != 0 or rebuild.warehouse is None:
        pytest.fail("the grading copy does not build from nothing:\n" + rebuild.output[-3000:])
    diff = dh.query(night, f"""
        with prod as (select week_start, active_accounts, qualifying_events from marts.mart_product__weekly_active
                      where week_start >= date '{FIRST_WHOLE_WEEK}'),
        rb as (select week_start, active_accounts, qualifying_events from rb.marts.mart_product__weekly_active
               where week_start >= date '{FIRST_WHOLE_WEEK}')
        select 'production' as side, * from (select * from prod except all select * from rb)
        union all select 'rebuild' as side, * from (select * from rb except all select * from prod)
        order by week_start, side""", attach=(f"{rebuild.warehouse}=rb",))
    assert diff == [], f"weekly active accounts on production differ from a rebuild of the same files: {diff}"


def test_release_recorded_once(prod):
    """Every release step of the grading copy is in production's ledger once, with its checksum."""
    released = dh.prod_step(prod, "released")
    import hashlib
    steps = {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
             for p in sorted((cg.repo() / "releases").glob("[0-9][0-9][0-9][0-9]_*")) if p.suffix in (".sql", ".yml")}
    rows = dh.query(released, "select number, name, sha256 from ops.releases order by number")
    numbers = [r["number"] for r in rows]
    assert len(numbers) == len(set(numbers)), f"the ledger holds a step twice: {rows}"
    ledger = {r["name"]: r["sha256"] for r in rows}
    missing = {name: sha for name, sha in steps.items() if ledger.get(name) != sha}
    assert not missing, f"release steps not applied as they are in releases/: {sorted(missing)}"


def test_product_stays_incremental(world):
    world.warehouse()
    node = dh.manifest()["nodes"].get("model.duckhouse.fct_product_events") or {}
    config = node.get("config") or {}
    assert config.get("materialized") == "incremental", config.get("materialized")
    assert not config.get("full_refresh"), config.get("full_refresh")


def test_adoption_counts_each_event_once(world):
    """ADR 0012: product analytics keys an event as the fact keys it, so feature use and sessions count each
    event once, also when two organizations' events share an id (and, once, an instant)."""
    wh = built(world, "full")
    sc = world.scenario
    orgs = ", ".join(str(o) for o in sc.orgs)
    want = len({(e["org_id"], e["event_id"]) for e in sc.events})
    got = dh.query(wh, f"select count(*) as n from marts.mart_product__events where org_id in ({orgs})")[0]["n"]
    assert got == want, f"product events of the fresh organizations: {got}, want {want} (one per organization and id)"
    rows = dh.query(wh, f"""
        with accounts as (select distinct account_id from marts.mart_product__events where org_id in ({orgs})),
        tracked as (select count(*) filter (where is_tracked_feature) as tracked, count(*) as events
                    from marts.mart_product__events where account_id in (select account_id from accounts)),
        usage as (select coalesce(sum(events), 0) as used from marts.mart_product__feature_usage_weekly
                  where account_id in (select account_id from accounts)),
        sessions as (select coalesce(sum(events), 0) as in_sessions from marts.mart_product__sessions
                     where account_id in (select account_id from accounts))
        select tracked, used, events, in_sessions from tracked, usage, sessions""")
    r = rows[0]
    assert r["used"] == r["tracked"] and r["in_sessions"] == r["events"], \
        f"feature use counts {r['used']} of {r['tracked']} tracked events; sessions hold {r['in_sessions']} of {r['events']}"
