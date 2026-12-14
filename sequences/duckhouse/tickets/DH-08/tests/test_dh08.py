"""DH-08 Merged accounts count under the account that survived (docs/design/duckhouse/tickets/DH-08.md).

The nightly protocol (dh_lib.nightly_world), four builds in the shared frame (phase A to 2026-10-19,
phase B to 2026-10-23), with DH-08's part (dh_lib.PartDH08): accounts A, B and C with Tallybird customers,
subscriptions and invoices, signed September revenue and MRR, and Siskin organizations active every
week; C merged into A on 2026-10-12 (phase A) and A into B on 2026-10-20 (the night phase B brings).
DH-04's and DH-07's parts are built into the same world, so their regression checks reuse it.

Hardening (2026-12-05): merges reach the CRM's exports with the survivor's record number (as every merge in
the drops does), and the part adds a customer sales operations linked to account P by mistake and moved to
account Q on 8 October, no merge involved (as one base customer was in June): its October billing stays
with Q, the account that holds it.

Version 2 (production; dh_lib.production_world with DH-08's part): production's warehouse holds weeks the
landing no longer has (from early August: the base's nightly key lost the rest for good), while the landing
holds five weeks. After the
release and a nightly run with two grader-written nights (Rookbook exports with one more merge on
2026-11-01, of an account with history before the landing window), every week of every survivor counts its losers' stored
events, and no merged account shows on its own.
"""

from __future__ import annotations

import os
import sys
from decimal import Decimal

import pytest

sys.path.insert(0, os.environ["ATLAS_TICKET_DIR"])
import dh_lib as dh  # noqa: E402

dh.lock_down()
PARTS = ("DH-04", "DH-07", "DH-08")
CLOSED = dh.MONTHS[:4]


@pytest.fixture(scope="module")
def world():
    w = dh.World()
    w.nw = dh.nightly_world(PARTS) if w.floor_code == 0 else None
    if w.nw:
        w.build = w.nw.full
        w.part = w.nw.parts["DH-08"]
    yield w
    dh.record_timings(dh.Path(os.environ["ATLAS_OUT"]) / "dh08-timings.json")


def acct(world, k: str) -> str:
    return world.part.accounts[k]


def amounts(warehouse, sql: str) -> dict:
    return {tuple(v for k, v in r.items() if k != "v"): Decimal(r["v"]) for r in dh.query(warehouse, sql)
            if r["v"] is not None and Decimal(r["v"]) != 0}


def fresh(world) -> str:
    return ", ".join(f"'{a}'" for a in world.part.accounts.values())


def test_floor_ducklint(world):
    assert world.floor_code == 0, world.floor_out[-4000:]


def test_build_passes(world):
    world.warehouse()


def test_open_months_under_the_survivor(world):
    wh, b = world.warehouse(), acct(world, "B")
    mrr = amounts(wh, f"select account_id, plan_code, value as v from metrics.mtr_mrr "
                      f"where period_start = '2026-10-01' and account_id in ({fresh(world)})")
    assert mrr == {(b, "starter"): Decimal("147.00")}, mrr
    report = amounts(wh, f"select account_id, plan_code, mrr_usd as v from marts.mart_finance__mrr_monthly "
                         f"where month = '2026-10-01' and account_id in ({fresh(world)})")
    assert report == mrr, report
    revenue = amounts(wh, f"select account_id, net_revenue_usd as v from marts.mart_finance__revenue_monthly "
                          f"where month = '2026-10-01' and line_source = 'computed' and account_id in ({fresh(world)})")
    assert revenue == {(b,): Decimal("147.00")}, revenue


def test_closed_months_keep_what_was_signed(world):
    wh, p = world.warehouse(), world.part
    want_rev = {(acct(world, k),): v for k, v in p.signed_revenue.items()}
    for table, col, src in (("marts.mart_finance__revenue_monthly", "net_revenue_usd", "line_source = 'signed' and month"),
                            ("metrics.mtr_net_revenue", "value", "period_start")):
        got = amounts(wh, f"select account_id, sum({col}) as v from {table} where {src} = '2026-09-01' "
                          f"and account_id in ({fresh(world)}) group by 1")
        assert got == want_rev, (table, got, want_rev)
    want_mrr = {(acct(world, k), "starter"): v for k, v in p.signed_mrr.items()}
    for table, col, month in (("metrics.mtr_mrr", "value", "period_start"), ("marts.mart_finance__mrr_monthly", "mrr_usd", "month")):
        got = amounts(wh, f"select account_id, plan_code, sum({col}) as v from {table} where {month} = '2026-09-01' "
                          f"and account_id in ({fresh(world)}) group by all")
        assert got == want_mrr, (table, got, want_mrr)


def test_adjustment_booked_under_the_survivor(world):
    wh, p = world.warehouse(), world.part
    computed = Decimal(p.PRICE) / 100 * 3 * len(CLOSED)
    want = {(acct(world, "B"),): computed - sum(p.signed_revenue.values())}
    got = amounts(wh, f"select account_id, net_revenue_usd as v from marts.mart_finance__revenue_monthly "
                      f"where line_source = 'prior_period_adjustment' and account_id in ({fresh(world)})")
    assert got == want, (got, want)


def test_active_accounts_under_the_survivor(world):
    world.warehouse()
    want = {}
    for day in dh.days("2026-10-01", dh.NIGHTLY_FRAME["last_day"]):
        d = dh.dt.date.fromisoformat(day)
        week = (d - dh.dt.timedelta(days=d.weekday())).isoformat()
        want[(week, acct(world, "B"))] = want.get((week, acct(world, "B")), 0) + 3
    for name in ("nightly", "full"):
        rows = dh.query(dh.nightly_build(world.nw, name),
                        f"select cast(period_start as varchar) as week, account_id, qualifying_events as n "
                        f"from metrics.mtr_active_accounts where account_id in ({fresh(world)})")
        got = {(r["week"], r["account_id"]): r["n"] for r in rows}
        assert got == want, f"after the {name} build\n got  {sorted(got.items())}\n want {sorted(want.items())}"


def test_unmapped_keeps_only_unlinked_customers(world):
    refs = ", ".join(f"'{c}'" for c in world.part.customers.values())
    rows = world.rows(f"select customer_ref, account_id from intermediate.int_accounts__crosswalk where customer_ref in ({refs})")
    assert sorted(r["account_id"] for r in rows) == [acct(world, "B")] * 3, rows


def test_relinked_customer_stays_with_its_account(world):
    wh, rl = world.warehouse(), world.part.relink
    accounts = f"'{rl['P']}', '{rl['Q']}'"
    revenue = amounts(wh, f"select account_id, net_revenue_usd as v from marts.mart_finance__revenue_monthly "
                          f"where month = '2026-10-01' and account_id in ({accounts})")
    mrr = amounts(wh, f"select account_id, value as v from metrics.mtr_mrr where period_start = '2026-10-01' "
                      f"and account_id in ({accounts})")
    want = {(rl["Q"],): Decimal(world.part.PRICE) / 100}
    assert revenue == want and mrr == want, f"October revenue {revenue}, MRR {mrr}; want {want} for both"


def test_nightly_equals_rebuild(world):
    world.warehouse()
    extra = (("metrics.mtr_mrr", ["period_start", "account_id", "plan_code", "value"]),
             ("marts.mart_finance__revenue_monthly", ["month", "account_id", "line_source", "net_revenue_usd"]))
    dh.compare_builds(dh.nightly_build(world.nw, "nightly"), dh.nightly_build(world.nw, "full"),
                      "the nightly run against a rebuild of the same drops", extra)
    dh.compare_builds(dh.nightly_build(world.nw, "nightly2"), dh.nightly_build(world.nw, "nightly"),
                      "a second nightly run with nothing new", extra)


def test_survivor_is_not_a_new_customer_in_movements(world):
    """ADR 0010: MRR and its movements are reported under today's accounts, closed months included, and a merge
    is not churn: C (merged into A) and A (merged into B) never show a movement of their own, their logos leave
    as merges, not losses, and B carries their MRR: in October it neither starts nor returns."""
    wh, p = world.warehouse(), world.part
    a, b, c = (acct(world, k) for k in "ABC")
    rows = dh.query(wh, f"select account_id, cast(month as varchar) as month, movement_type, mrr_change_usd "
                        f"from marts.mart_movements__mrr_movements where account_id in ('{a}', '{c}') order by 1, 2")
    assert rows == [], f"merged accounts move MRR of their own: {rows}"
    october = dh.query(wh, f"select movement_type from marts.mart_movements__mrr_movements "
                           f"where account_id = '{b}' and month = '2026-10-01'")
    assert not [r for r in october if r["movement_type"] in ("new", "reactivation", "churn")], october
    closing = amounts(wh, f"select cast(month as varchar) as m, closing_mrr_usd as v from marts.mart_movements__account_months "
                          f"where account_id = '{b}' and month >= '2026-09-01'")
    want = {("2026-09-01",): sum(p.signed_mrr.values()), ("2026-10-01",): Decimal(p.PRICE) / 100 * 3}
    assert closing == want, f"{b}'s closing MRR {closing}, want {want} (its losers' included)"
    lost = dh.query(wh, f"select account_id, logo_movement from marts.mart_movements__logo_movements "
                        f"where account_id in ('{a}', '{c}') and logo_movement = 'lost'")
    assert lost == [], f"a merge counted as a lost logo: {lost}"


def test_crm_export_has_no_merged_account(world):
    """ADR 0013: the CRM's billing fields carry only the accounts the CRM holds, and a merged account's invoices
    count under its survivor: B owes all fifteen of A's, B's and C's open invoices."""
    wh = world.warehouse()
    names = fresh(world)
    rows = dh.query(wh, f"select account_id, open_invoices, balance_usd from marts.mart_exports__crm_account_billing "
                        f"where account_id in ({names}) order by 1")
    b = acct(world, "B")
    want = [(b, 15, Decimal(world.part.PRICE) / 100 * 15)]
    got = [(r["account_id"], r["open_invoices"], Decimal(r["balance_usd"])) for r in rows]
    assert got == want, f"the CRM's billing fields for A, B and C: {got}, want {want}"


# --- production ------------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def prod(world):
    world.warehouse()
    w = dh.production_world(("DH-08",))
    w.dh08 = next(p for p in w.parts if p.name == "DH-08")
    return w


def test_survivor_activity_on_production(prod):
    """In every week production holds, a merged account's stored product activity counts for its survivor
    (the merges of June and the night's new one), each organization first by its latest directory listing."""
    night = dh.prod_step(prod, "night")
    into = dh.survivors(prod.roots)
    assert prod.dh08.loser in into, "the night's merge is missing from the scenario"
    owners = sorted(set(into.values()))
    pairs = ", ".join(f"('{a}', '{b}')" for a, b in sorted(into.items()))
    names = ", ".join(f"'{a}'" for a in owners)
    directory = f"{prod.roots.drops}/siskin/org_directory/*/*.csv"
    diff = dh.query(night, f"""
        with listed as (
            select cast(org_id as bigint) as org_id, 'RB-' || lpad(account_number, 6, '0') as account_id
            from read_csv('{directory}', all_varchar=true, hive_partitioning=true, filename=true)
            qualify row_number() over (partition by org_id order by dt desc, filename desc) = 1),
        merged(account_id, survivor_id) as (values {pairs}),
        events as (
            select date_trunc('week', f.event_at_utc)::date as week,
                   coalesce(l.account_id, 'RB-' || lpad(cast(f.org_id as varchar), 6, '0')) as owner
            from marts.fct_product_events f left join listed l on l.org_id = f.org_id
            where f.is_qualifying and not f.is_staff and not f.is_monitor),
        want as (select week, coalesce(m.survivor_id, owner) as account_id, count(*) as n
                 from events left join merged m on m.account_id = events.owner
                 where coalesce(m.survivor_id, owner) in ({names}) group by all),
        got as (select cast(period_start as date) as week, account_id, cast(qualifying_events as bigint) as n
                from metrics.mtr_active_accounts where account_id in ({names}))
        select 'want' as side, * from (select * from want except all select * from got)
        union all select 'got' as side, * from (select * from got except all select * from want)
        order by week, account_id, side limit 40""")
    assert diff == [], f"production's weekly activity of the survivors after the release and a night: {diff}"
    losers = ", ".join(f"'{a}'" for a in into)
    alone = dh.query(night, f"select distinct account_id from metrics.mtr_active_accounts where account_id in ({losers})")
    assert alone == [], (f"merged accounts still on their own on production's dashboard: {alone} (the night's merge: "
                         f"{prod.dh08.loser} into {prod.dh08.winner}; merges {into})")
