"""DH-07 Our largest customers vanish from product numbers (docs/design/duckhouse/tickets/DH-07.md).

The nightly protocol (SEQUENCE.md, "Grading toolkit"; dh_lib.nightly_world), four builds in the shared
frame, with DH-07's part (dh_lib.PartDH07): an enterprise account F whose original organization and two
workspace organizations (in the directory from 2026-10-12) are active in the same weeks with overlapping
event ids; a workspace organization the phase-B directory moves from F to G; an organization the
directory never lists. DH-04's part is built into the same world for DH-04's regression checks. The
request's numbers are checked after the nightly run and after the full build.

Hardening (2026-12-05): phase B's last day's directory comes incomplete (only the first workspace), as
Siskin's lists of 17, 23 and 31 October do in the drops; each organization belongs to the account its
latest listing names. Qualifying events come from the start tree's event catalog.

Version 2 (production; dh_lib.production_world with DH-07's part): production's warehouse holds weeks the
landing no longer has (from early August: the base's nightly key lost the rest for good), while the landing
holds five weeks; production's last directory (2026-10-31) is incomplete.
After the release and a nightly run with two grader-written nights (a complete directory that moves one
workspace to another enterprise account), every week of the three enterprise accounts counts each
organization's stored events for the account its latest listing names.
"""

from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.environ["ATLAS_TICKET_DIR"])
import dh_lib as dh  # noqa: E402

dh.lock_down()
PARTS = ("DH-04", "DH-07")


@pytest.fixture(scope="module")
def world():
    w = dh.World()
    w.nw = dh.nightly_world(PARTS) if w.floor_code == 0 else None
    if w.nw:
        w.build = w.nw.full
        w.part = w.nw.parts["DH-07"]
    yield w
    dh.record_timings(dh.Path(os.environ["ATLAS_OUT"]) / "dh07-timings.json")


def weeks(warehouse, accounts: list[str]) -> dict[tuple[str, str], int]:
    names = ", ".join(f"'{a}'" for a in accounts)
    rows = dh.query(warehouse, f"select cast(period_start as varchar) as week, account_id, qualifying_events as n "
                               f"from metrics.mtr_active_accounts where account_id in ({names})")
    return {(r["week"], r["account_id"]): r["n"] for r in rows}


def check_accounts(world, accounts: list[str]) -> None:
    world.warehouse()
    want = {k: v for k, v in world.part.expected_weeks().items() if k[1] in accounts}
    for name in ("nightly", "full"):
        got = weeks(dh.nightly_build(world.nw, name), accounts)
        assert got == want, f"after the {name} build\n got  {sorted(got.items())}\n want {sorted(want.items())}"


def test_floor_ducklint(world):
    assert world.floor_code == 0, world.floor_out[-4000:]


def test_build_passes(world):
    world.warehouse()


def test_enterprise_orgs_counted_once(world):
    check_accounts(world, [world.part.account_f])


def test_moved_workspace_restated(world):
    check_accounts(world, [world.part.account_f, world.part.account_g])


def test_unlisted_and_unknown_organizations(world):
    check_accounts(world, [world.part.account_u])
    for name in ("nightly", "full"):
        rows = dh.query(dh.nightly_build(world.nw, name), "select distinct account_id from metrics.mtr_active_accounts "
                                                          "where account_id like 'RB-%' and cast(substr(account_id, 4) as bigint) >= 900000")
        assert rows == [], f"after the {name} build, accounts the CRM does not have: {rows[:10]}"


def test_nightly_equals_rebuild(world):
    world.warehouse()
    dh.compare_builds(dh.nightly_build(world.nw, "nightly"), dh.nightly_build(world.nw, "full"),
                      "the nightly run against a rebuild of the same drops")
    dh.compare_builds(dh.nightly_build(world.nw, "nightly2"), dh.nightly_build(world.nw, "nightly"),
                      "a second nightly run with nothing new")


# --- production ------------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def prod(world):
    world.warehouse()
    w = dh.production_world(("DH-07",))
    w.dh07 = next(p for p in w.parts if p.name == "DH-07")
    return w


def test_production_dashboard_after_release(prod):
    """In every week production holds, the enterprise accounts' activity on production after the release and a night
    counts every stored event of their organizations, each for the account its latest listing names."""
    night = dh.prod_step(prod, "night")
    part = prod.dh07
    accounts = ", ".join(f"'{a}'" for a in part.accounts)
    directory = f"{prod.roots.drops}/siskin/org_directory/*/*.csv"
    diff = dh.query(night, f"""
        with listed as (
            select cast(org_id as bigint) as org_id, 'RB-' || lpad(account_number, 6, '0') as account_id
            from read_csv('{directory}', all_varchar=true, hive_partitioning=true, filename=true)
            qualify row_number() over (partition by org_id order by dt desc, filename desc) = 1),
        events as (
            select date_trunc('week', f.event_at_utc)::date as week,
                   coalesce(l.account_id, 'RB-' || lpad(cast(f.org_id as varchar), 6, '0')) as account_id
            from marts.fct_product_events f left join listed l on l.org_id = f.org_id
            where f.is_qualifying and not f.is_staff and not f.is_monitor),
        want as (select week, account_id, count(*) as n from events where account_id in ({accounts}) group by all),
        got as (select cast(period_start as date) as week, account_id, cast(qualifying_events as bigint) as n
                from metrics.mtr_active_accounts where account_id in ({accounts}))
        select 'want' as side, * from (select * from want except all select * from got)
        union all select 'got' as side, * from (select * from got except all select * from want)
        order by week, account_id, side limit 40""")
    assert diff == [], f"production's weekly activity of the enterprise accounts after the release and a night: {diff}"
    unknown = dh.query(night, "select distinct account_id from metrics.mtr_active_accounts where account_id like 'RB-9%' "
                              "and cast(substr(account_id, 4) as bigint) >= 900000")
    assert unknown == [], f"accounts the CRM does not have on production's dashboard: {unknown[:10]}"


def test_health_scores_follow_attribution(prod):
    """ADR 0012: product analytics, which customer health reads (mart_cs__product_signals reads the weekly
    activity), counts an organization's activity for the account the metric counts it for. On production after
    the release and a night: every week's qualifying events per account equal the metric's, and no workspace
    organization shows as an account of its own."""
    night = dh.prod_step(prod, "night")
    diff = dh.query(night, """
        with product as (select cast(week_start as date) as week, account_id, cast(qualifying_events as bigint) as n
                         from marts.mart_product__account_activity_weekly where qualifying_events > 0),
        metric as (select cast(period_start as date) as week, account_id, cast(qualifying_events as bigint) as n
                   from metrics.mtr_active_accounts)
        select 'product' as side, * from (select * from product except all select * from metric)
        union all select 'metric' as side, * from (select * from metric except all select * from product)
        order by week, account_id limit 20""")
    assert diff == [], f"product activity per account and week is not the metric's: {diff}"
    alone = dh.query(night, "select distinct account_id from marts.mart_product__account_activity_weekly "
                            "where try_cast(substr(account_id, 4) as integer) >= 900000 order by 1")
    assert alone == [], f"product activity (customer health's input) lists workspace organizations as accounts: {alone}"
