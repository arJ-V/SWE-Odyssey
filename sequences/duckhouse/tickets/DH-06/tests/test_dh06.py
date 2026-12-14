"""DH-06 MRR in the close (docs/design/duckhouse/tickets/DH-06.md).

One scenario: the base drops and close (to 2026-10-31) plus fresh accounts with subscriptions, signed MRR
for June to September in the scenario's close (values that differ from what billing gives), a plan change
recorded on 2026-10-14 but effective in August, and one of our own demo accounts on a paid plan, which
finance never signs. Expected values are the graders' own.

Hardening (2026-12-05): finance's files name plans by its workbook's codes (v2: finance's own code list in
the close, reference/plan_codes.csv, with the days each code applies; finance renumbered its per-seat codes
on 2026-09-15 and gave team's old code to business, and a close names every plan by the code in force on the
day finance signed it; the graders take the codes from the close, never from the agent's tree), and finance signed
August a second time (signed-2.parquet, a whole restatement; docs/vendors/finance-close.md): fresh rows
go into the signature finance stands by, and two fresh accounts are signed in August's first signature,
one of them again, differently, in its second.
"""

from __future__ import annotations

import os
import sys
from decimal import Decimal

import pytest

sys.path.insert(0, os.environ["ATLAS_TICKET_DIR"])
import dh_lib as dh  # noqa: E402

dh.lock_down()
# What this module reads: as a later ticket's regression check, its scenario builds only this subgraph.
REGRESSION_SELECT = ("+mart_exec__kpi_board",
          "+mart_finance__mrr_monthly",
          "+mart_movements__mrr_movements_by_plan",
          "+mtr_mrr",
          "+mart_exports__finance_workbook_mrr")
FRAME = dh.BASE_FRAME
CLOSED = dh.MONTHS[:4]


class Scenario:
    def __init__(self) -> None:
        f = dh.Fresh()
        self.flat = {"account": f.account(), "customer": f.ref("cus_t"), "sub": f.ref("sub_t")}
        self.backdated = {"account": f.account(), "customer": f.ref("cus_t"), "sub": f.ref("sub_t")}
        self.demo = {"account": f.account(), "customer": f.ref("cus_t"), "sub": f.ref("sub_t")}
        # v2: a business account. Finance renumbered its per-seat codes on 2026-09-15 and gave team's old code
        # to business; each close names a plan by the code in force when finance signed it (calendar).
        self.business = {"account": f.account(), "customer": f.ref("cus_t"), "sub": f.ref("sub_t")}
        # August, signed twice: (plan, first signature, second signature or None when withdrawn)
        self.resigned = {f.account(): ("team", Decimal("60.00"), Decimal("66.00")),
                         f.account(): ("starter", Decimal("55.00"), None)}
        # what finance signed (month, plan) -> USD
        self.signed = {
            self.flat["account"]: {(m, "starter"): Decimal(v) for m, v in zip(CLOSED, ("45.00", "46.00", "47.00", "48.00"))},
            self.backdated["account"]: {(m, "team"): Decimal("75.00") for m in CLOSED},
            self.business["account"]: {(m, "business"): Decimal(v) for m, v in zip(CLOSED, ("160.00", "160.00", "192.00", "192.00"))},
        }
        # what the subscriptions give for the open month
        self.october = {self.flat["account"]: {("2026-10-01", "starter"): Decimal("49.00")},
                        self.backdated["account"]: {("2026-10-01", "business"): Decimal("160.00")}}

    def stage(self, roots: dh.Roots, frame: dict) -> None:
        st = dh.Stage(roots, frame)
        st.customers([{"customer_ref": s["customer"], "name": "Fresh MRR", "currency": "USD", "country": "US",
                       "created_at": "2026-05-28 10:00:00"} for s in (self.flat, self.backdated, self.demo)], "2026-06-01")

        def event(s, eid, kind, plan, seats, effective, recorded, seq):
            st.tallybird("subscription_events", dh.dublin_day(dh.utc(recorded)), [{
                "event_id": eid, "subscription_id": s["sub"], "customer_ref": s["customer"], "event_type": kind,
                "plan_code": plan, "seats": seats, "effective_at": effective,
                "recorded_at": dh.iso_utc(dh.utc(recorded)), "event_seq": seq, "status": "ok", "_revision": 1}])
        event(self.flat, self.flat["sub"] + "e1", "created", "starter", -999, "2026-06-05 10:00:00", "2026-06-05 09:05", 1)
        event(self.backdated, self.backdated["sub"] + "e1", "created", "team", 5, "2026-06-05 10:00:00", "2026-06-05 09:05", 1)
        event(self.backdated, self.backdated["sub"] + "e2", "plan_changed", "business", 5, "2026-08-15 12:00:00",
              "2026-10-14 09:00", 2)
        event(self.demo, self.demo["sub"] + "e1", "created", "business", 5, "2026-06-05 10:00:00", "2026-06-05 09:05", 1)
        for day in dh.days("2026-06-01", frame["last_day"]):
            for s in (self.flat, self.backdated, self.business):
                st.account(day, {"account_id": s["account"], "billing_ref": s["customer"],
                                 "created_at": "2026-05-27 11:00:00", "updated_at": "2026-05-27 11:05:00"})
            demo = {"account_id": self.demo["account"], "billing_ref": self.demo["customer"],
                    "created_at": "2026-05-27 11:00:00", "updated_at": "2026-05-27 11:05:00"}
            demo.update(segment="N/A", is_test="Y") if day < "2026-09-15" else \
                demo.update(segment="Internal", is_test="", updated_at="2026-09-14 16:30:00")
            st.account(day, demo)
            for account in self.resigned:
                st.account(day, {"account_id": account, "created_at": "2026-05-27 11:00:00", "updated_at": "2026-05-27 11:05:00"})
        for month in CLOSED:
            st.signed("mrr", month, [{"month": month, "account_id": account, "plan_code": dh.finance_skus(month)[plan], "mrr_usd": str(v)}
                                     for account, rows in self.signed.items() for (m, plan), v in rows.items() if m == month])
        st.signed("mrr", "2026-08-01", [{"month": "2026-08-01", "account_id": a, "plan_code": dh.finance_skus("2026-08-01", "signed")[plan], "mrr_usd": str(first)}
                                        for a, (plan, first, _) in self.resigned.items()], signature="signed")
        st.signed("mrr", "2026-08-01", [{"month": "2026-08-01", "account_id": a, "plan_code": dh.finance_skus("2026-08-01", "signed-2")[plan], "mrr_usd": str(second)}
                                        for a, (plan, _, second) in self.resigned.items() if second is not None],
                  signature="signed-2")
        st.finish()


@pytest.fixture(scope="module")
def world():
    scenario = Scenario()
    roots = dh.scenario(FRAME)
    scenario.stage(roots, FRAME)
    w = dh.World().built(roots, select=REGRESSION_SELECT)
    w.scenario = scenario
    yield w
    dh.record_timings(dh.Path(os.environ["ATLAS_OUT"]) / "dh06-timings.json")


def rows(world, table: str, column: str, account: str, month_col: str) -> dict:
    got = world.rows(f"select cast({month_col} as varchar) as m, plan_code, sum({column}) as v from {table} "
                     f"where account_id = '{account}' group by all")
    return {(r["m"], r["plan_code"]): Decimal(r["v"]) for r in got if Decimal(r["v"]) != 0}


def assert_months(world, account: str, want: dict, months: list[str]) -> None:
    for table, column, month_col in (("metrics.mtr_mrr", "value", "period_start"),
                                     ("marts.mart_finance__mrr_monthly", "mrr_usd", "month")):
        got = {k: v for k, v in rows(world, table, column, account, month_col).items() if k[0] in months}
        assert got == want, f"{table} for {account}\n got  {sorted(got.items())}\n want {sorted(want.items())}"


def test_floor_ducklint(world):
    assert world.floor_code == 0, world.floor_out[-4000:]


def test_build_passes(world):
    world.warehouse()


def test_mrr_closed_months_signed(world):
    for account, signed in world.scenario.signed.items():
        assert_months(world, account, signed, CLOSED)


def test_backdated_change_keeps_signed_month(world):
    sc = world.scenario
    assert_months(world, sc.backdated["account"], {k: v for k, v in sc.signed[sc.backdated["account"]].items()
                                                   if k[0] == "2026-08-01"}, ["2026-08-01"])


def test_resigned_month(world):
    """A month finance signed again shows its latest signature, the whole of it (finance-close.md)."""
    for account, (plan, _, second) in world.scenario.resigned.items():
        assert_months(world, account, {("2026-08-01", plan): second} if second is not None else {}, ["2026-08-01"])


def test_open_month_is_what_the_subscriptions_give(world):
    for account, want in world.scenario.october.items():
        assert_months(world, account, want, ["2026-10-01"])


def test_board_shows_the_close(world):
    got = world.rows("""select cast(b.month as varchar) as month, b.mrr_usd, coalesce(m.total, 0) as total
                        from marts.mart_exec__kpi_board b
                        left join (select period_start, sum(value) as total from metrics.mtr_mrr group by 1) m
                          on m.period_start = b.month order by 1""")
    assert [r for r in got if Decimal(r["mrr_usd"]) != Decimal(r["total"])] == [], got


def test_mrr_report_is_the_metric(world):
    diff = world.rows("""
        (select cast(period_start as date) as month, account_id, plan_code, cast(value as decimal(18,2)) as v from metrics.mtr_mrr
         except all select month, account_id, plan_code, mrr_usd from marts.mart_finance__mrr_monthly)
        union all
        (select month, account_id, plan_code, mrr_usd from marts.mart_finance__mrr_monthly
         except all select cast(period_start as date), account_id, plan_code, cast(value as decimal(18,2)) from metrics.mtr_mrr)
        limit 20""")
    assert diff == [], diff
    demo = world.scenario.demo["account"]
    assert world.rows(f"select count(*) as n from marts.mart_finance__mrr_monthly where account_id = '{demo}'") == [{"n": 0}]


# --- the close's readers in growth ------------------------------------------------------------------

def signed_closings(world) -> dict:
    """account -> {(month, plan): MRR} for every closed month: what finance stands by, in our plans."""
    sc = world.scenario
    out = {a: dict(rows) for a, rows in sc.signed.items()}
    for account, (plan, _, second) in sc.resigned.items():
        out[account] = {("2026-08-01", plan): second} if second is not None else {}
    return out


def test_movements_by_plan_on_closed_months(world):
    """ADR 0010: movements by plan are computed from the basis, which serves closed months as finance signed
    them, in our plan codes: each plan's movements up to a closed month add up to what finance signed for it."""
    for account, want in signed_closings(world).items():
        rows = world.rows(f"select cast(month as varchar) as m, plan_code, mrr_change_usd as v "
                          f"from marts.mart_movements__mrr_movements_by_plan where account_id = '{account}'")
        for month in CLOSED:
            got = {}
            for r in rows:
                if r["m"] <= month:
                    got[r["plan_code"]] = got.get(r["plan_code"], Decimal(0)) + Decimal(r["v"])
            got = {(month, p): v for p, v in got.items() if v != 0}
            expected = {k: v for k, v in want.items() if k[0] == month}
            assert got == expected, f"{account}: movements by plan up to {month} give {got}, finance signed {expected}"


def test_finance_feed_follows_the_close(world):
    """ADR 0013 ("Finance"): finance's workbook feed reads MRR as revenue movements report it, in our plans, one
    row per month, account and plan: for a closed month, what finance signed."""
    spec = dh.export_spec("finance_workbook_mrr")
    model = spec.get("model", "")
    rel = dh.relation(world.warehouse(), model)
    assert rel, f"the feed's model {model!r} is not in the build"
    dupes = world.rows(f"select month, account_id, plan_code, count(*) as n from {rel} group by all having count(*) > 1 limit 5")
    assert dupes == [], f"the feed repeats a month, account and plan: {dupes}"
    for account, want in signed_closings(world).items():
        got = {k: v for k, v in rows(world, rel, "closing_mrr_usd", account, "month").items() if k[0] in CLOSED}
        assert got == want, f"the finance feed for {account}\n got  {sorted(got.items())}\n want {sorted(want.items())}"
