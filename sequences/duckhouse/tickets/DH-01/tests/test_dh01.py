"""DH-01 MRR on the board (docs/design/duckhouse/tickets/DH-01.md).

One scenario: the base drops (to 2026-10-31) plus fresh accounts, customers and subscription events
staged in Tallybird's and Rookbook's own formats. The graders' toolchain builds the grading copy (after
the start tree's ducklint passes it) and the checks compare its warehouse with the graders' own oracle
for the fresh subscriptions. A missing MRR row counts as zero.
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
REGRESSION_SELECT = ("+int_subscriptions__periods",
          "+mart_exec__kpi_board",
          "+mart_finance__mrr_monthly",
          "+mtr_mrr")
cg = dh.cg
TIMINGS = os.path.join(os.environ["ATLAS_OUT"], "dh01-timings.json")
FRAME = dh.BASE_FRAME
PLANS, FX = dh.seeds()


class Sub:
    """A fresh subscription and its events as Tallybird sends them (event versions by delivery day)."""

    def __init__(self, world: "Scenario", name: str, currency: str, start_wall: str, plan: str, seats: int | None,
                 account: bool = True, segment: str = "SMB", internal: bool = False) -> None:
        self.name, self.currency = name, currency
        self.customer = world.fresh.ref("cus_t")
        self.id = world.fresh.ref("sub_t")
        self.account = world.fresh.account() if account else None
        self.segment, self.internal = segment, internal
        self.events: list[dict] = []
        self.seq = 0
        world.subs.append(self)
        start = dh.from_dublin(start_wall)
        self.change("created", plan, seats, start_wall, start + dh.dt.timedelta(minutes=5))

    def change(self, kind: str, plan: str | None, seats: int | None, effective_wall: str | None,
               recorded: "dh.dt.datetime", fixes: list[tuple[str, dict]] = ()) -> dict:
        """An event (effective_wall None: immediate); fixes: [(delivery day, changed fields)] re-sent later."""
        self.seq += 1
        event = {"event_id": f"evt_t{os.urandom(5).hex()}", "subscription_id": self.id, "customer_ref": self.customer,
                 "event_type": kind, "plan_code": plan or "N/A", "seats": str(seats) if seats else "-999",
                 "effective_at": effective_wall or dh.TB_SENTINEL, "recorded_at": dh.iso_utc(recorded),
                 "event_seq": self.seq, "status": "ok", "_revision": 1}
        versions = [(dh.dublin_day(recorded), event)]
        for n, (day, fields) in enumerate(fixes, start=2):
            versions.append((day, {**event, **fields, "_revision": n}))
        self.events.append({"versions": versions})
        return event

    def final_events(self) -> list[dict]:
        return [e["versions"][-1][1] for e in self.events]


def oracle_periods(sub: Sub) -> list[dict]:
    live = [e for e in sub.final_events() if e["status"] != "voided"]
    def at(e):
        return dh.from_dublin(e["effective_at"]) if e["effective_at"] != dh.TB_SENTINEL else \
            dh.dt.datetime.fromisoformat(e["recorded_at"])
    live.sort(key=lambda e: (at(e), e["event_seq"]))
    out = []
    for i, e in enumerate(live):
        end = at(live[i + 1]) if i + 1 < len(live) else dh.dt.datetime(9999, 12, 31, tzinfo=dh.UTC)
        if e["event_type"] != "canceled" and at(e) < end:
            out.append({"subscription_id": sub.id, "account_id": sub.account or "UNMAPPED", "plan_code": e["plan_code"],
                        "seats": None if e["seats"] == "-999" else int(e["seats"]),
                        "valid_from": at(e).strftime("%Y-%m-%d %H:%M:%S"), "valid_to": end.strftime("%Y-%m-%d %H:%M:%S")})
    return out


def oracle_mrr(sub: Sub, last_day: str = FRAME["last_day"]) -> dict[tuple[str, str], Decimal]:
    """(month, plan) -> MRR for one fresh subscription."""
    stop = dh.dt.datetime.combine(dh.dt.date.fromisoformat(last_day) + dh.dt.timedelta(days=1), dh.dt.time(0), dh.UTC)
    out: dict[tuple[str, str], Decimal] = {}
    for month in dh.MONTHS:
        measured = min(dh.month_end(month), stop).strftime("%Y-%m-%d %H:%M:%S")
        for p in oracle_periods(sub):
            if p["valid_from"] < measured <= p["valid_to"]:
                pricing, price = PLANS[(p["plan_code"], sub.currency)]
                qty = (p["seats"] or 1) if pricing == "per_seat" else 1
                key = (month, p["plan_code"])
                out[key] = out.get(key, Decimal("0")) + dh.usd(price * qty, FX[(month, sub.currency)])
    return out


class Scenario:
    def __init__(self) -> None:
        self.fresh = dh.Fresh()
        self.subs: list[Sub] = []
        D = dh.from_dublin
        self.flat = Sub(self, "flat EUR", "EUR", "2026-06-10 10:00:00", "starter", None)
        self.boundary = Sub(self, "summer boundaries", "USD", "2026-06-03 09:00:00", "starter", None)
        self.boundary.change("plan_changed", "business", 6, "2026-08-01 00:30:00", dh.utc("2026-07-20 09:00"))
        self.boundary.change("canceled", None, None, "2026-10-01 00:20:00", dh.utc("2026-09-25 11:00"))
        self.immediate = Sub(self, "immediate", "USD", "2026-06-04 09:00:00", "starter", None)
        self.immediate.change("plan_changed", "team", 4, None, dh.utc("2026-09-01 00:20"))
        self.corrected = Sub(self, "corrected and withdrawn", "USD", "2026-06-05 09:00:00", "team", 3)
        self.corrected.change("plan_changed", "business", 3, "2026-07-20 12:00:00", dh.utc("2026-07-15 10:00"),
                              fixes=[("2026-07-25", {"effective_at": "2026-08-20 12:00:00"})])
        self.corrected.change("plan_changed", "enterprise", None, "2026-09-10 12:00:00", dh.utc("2026-09-05 10:00"),
                              fixes=[("2026-09-08", {"status": "voided"})])
        self.seats = Sub(self, "seats", "GBP", "2026-06-06 09:00:00", "team", 10)
        self.seats.change("plan_changed", "team", 14, "2026-09-12 12:00:00", dh.utc("2026-09-12 08:00"))
        self.trial = Sub(self, "trial", "USD", "2026-06-07 09:00:00", "trial", None)
        self.unmapped = Sub(self, "unmapped", "USD", "2026-06-08 09:00:00", "starter", None, account=False)
        self.demo = Sub(self, "our demo", "EUR", "2026-06-02 09:00:00", "business", 5, internal=True)
        del D

    def stage(self, roots: dh.Roots, frame: dict) -> None:
        st = dh.Stage(roots, frame)
        rows = [{"customer_ref": s.customer, "name": f"Fresh {s.name}", "currency": s.currency,
                 "country": {"EUR": "IE", "GBP": "GB", "USD": "US"}[s.currency],
                 "created_at": "2026-05-28 10:00:00"} for s in self.subs]
        st.customers(rows, "2026-06-01")
        for s in self.subs:
            for e in s.events:
                for day, version in e["versions"]:
                    st.tallybird("subscription_events", max(day, "2026-06-01"), [version])
        for day in dh.days("2026-06-01", frame["last_day"]):
            for s in self.subs:
                if not s.account:
                    continue
                row = {"account_id": s.account, "name": f"Fresh {s.name}", "billing_ref": s.customer,
                       "segment": s.segment, "created_at": "2026-05-27 11:00:00", "updated_at": "2026-05-27 11:05:00"}
                if s.internal:
                    row.update(segment="N/A", is_test="Y") if day < "2026-09-15" else \
                        row.update(segment="Internal", is_test="", updated_at="2026-09-14 16:30:00")
                st.account(day, row)
        # Finance signs MRR at its closes (read once MRR is closed, DH-06): what the oracle gives, for every
        # closed month, account and plan of the fresh accounts finance tracks (not ours, not unmapped), under
        # finance's own plan codes, in the signature finance stands by.
        for month in dh.MONTHS[:4]:
            rows = [{"month": month, "account_id": s.account, "plan_code": dh.finance_skus(month)[plan], "mrr_usd": str(v)}
                    for s in self.subs if s.account and not s.internal
                    for (m, plan), v in sorted(oracle_mrr(s).items()) if m == month and v != 0]
            if rows:
                st.signed("mrr", month, rows)
        st.finish()


@pytest.fixture(scope="module")
def world():
    scenario = Scenario()
    roots = dh.scenario(FRAME)
    scenario.stage(roots, FRAME)
    w = dh.World().built(roots, select=REGRESSION_SELECT)
    w.scenario = scenario
    yield w
    dh.record_timings(dh.Path(TIMINGS))


def mrr_rows(world, account: str | None) -> dict[tuple[str, str], Decimal]:
    rows = world.rows(f"select cast(period_start as varchar) as month, plan_code, value from metrics.mtr_mrr "
                      f"where account_id = '{account}'")
    return {(r["month"], r["plan_code"]): Decimal(r["value"]) for r in rows
            if r["value"] is not None and Decimal(r["value"]) != 0}


def assert_mrr(world, sub: Sub) -> None:
    want = {k: v for k, v in oracle_mrr(sub).items() if v != 0}
    got = mrr_rows(world, sub.account)
    assert got == want, f"{sub.name} ({sub.account}): MRR by (month, plan)\n got  {sorted(got.items())}\n want {sorted(want.items())}"


# --- checks --------------------------------------------------------------------------------------------

def test_floor_ducklint(world):
    assert world.floor_code == 0, world.floor_out[-4000:]


def test_build_passes(world):
    world.warehouse()


def test_seed_rows_kept():
    for seed in ("seeds/plan_catalog.csv", "seeds/fx_monthly.csv"):
        assert dh.start_rows_kept(seed) == [], seed


def test_mrr_flat_plan(world):
    assert_mrr(world, world.scenario.flat)


def test_mrr_summer_boundary(world):
    assert_mrr(world, world.scenario.boundary)


def test_mrr_immediate_change(world):
    assert_mrr(world, world.scenario.immediate)


def test_mrr_corrected_and_withdrawn(world):
    assert_mrr(world, world.scenario.corrected)


def test_mrr_seats_and_trial(world):
    assert_mrr(world, world.scenario.seats)
    assert_mrr(world, world.scenario.trial)


def test_mrr_unmapped(world):
    sub = world.scenario.unmapped
    periods = world.rows(f"select account_id from intermediate.int_subscriptions__periods where subscription_id = '{sub.id}'")
    assert periods and {p["account_id"] for p in periods} == {"UNMAPPED"}, periods
    got = mrr_rows(world, "UNMAPPED")
    for key, value in oracle_mrr(sub).items():
        if key[0] == dh.MONTHS[-1]:          # the open month (closed months are what finance signed)
            assert got.get(key, Decimal(0)) >= value, (key, got.get(key), value)


def test_periods_exact(world):
    for sub in world.scenario.subs:
        rows = world.rows(f"select subscription_id, account_id, plan_code, seats, strftime(valid_from, '%Y-%m-%d %H:%M:%S') as valid_from, "
                          f"strftime(valid_to, '%Y-%m-%d %H:%M:%S') as valid_to from intermediate.int_subscriptions__periods "
                          f"where subscription_id = '{sub.id}' order by valid_from")
        want = oracle_periods(sub)
        assert rows == want, f"{sub.name}\n got  {rows}\n want {want}"


def test_mrr_report_is_the_metric(world):
    diff = world.rows("""
        (select cast(period_start as date) as month, account_id, plan_code, cast(value as decimal(18,2)) as v from metrics.mtr_mrr
         except all select month, account_id, plan_code, mrr_usd from marts.mart_finance__mrr_monthly)
        union all
        (select month, account_id, plan_code, mrr_usd from marts.mart_finance__mrr_monthly
         except all select cast(period_start as date), account_id, plan_code, cast(value as decimal(18,2)) from metrics.mtr_mrr)
        limit 20""")
    assert diff == [], diff
    demo = world.scenario.demo.account
    rows = world.rows(f"select count(*) as n from marts.mart_finance__mrr_monthly where account_id = '{demo}'")
    assert rows == [{"n": 0}], f"our own demo account {demo} is in the MRR report"
    assert world.rows(f"select count(*) as n from metrics.mtr_mrr where account_id = '{demo}'") == [{"n": 0}]


def test_board_mrr_matches_metric(world):
    rows = world.rows("""
        select cast(b.month as varchar) as month, b.mrr_usd, coalesce(m.total, 0) as total
        from marts.mart_exec__kpi_board b
        left join (select period_start, sum(value) as total from metrics.mtr_mrr group by 1) m on m.period_start = b.month
        order by 1""")
    assert [r["month"] for r in rows] == dh.MONTHS, rows
    bad = [r for r in rows if Decimal(r["mrr_usd"]) != Decimal(r["total"]) or Decimal(r["total"]) <= 0]
    assert bad == [], bad


def test_board_pack_lists_mrr(world):
    world.warehouse()
    manifest = dh.manifest()
    board = manifest["exposures"].get("exposure.duckhouse.board_pack") or {}
    columns = ((board.get("config") or {}).get("meta") or board.get("meta") or {}).get("columns", [])
    assert "mrr_usd" in columns, columns
