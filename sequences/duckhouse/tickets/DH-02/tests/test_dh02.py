"""DH-02 Corrected invoices count twice (docs/design/duckhouse/tickets/DH-02.md).

One scenario: the base drops and close (to 2026-10-31) plus fresh accounts whose invoices Tallybird
corrects, voids and re-delivers, staged in Tallybird's own format (every revision re-sent whole, every
line under a new id), and two September invoices that the scenario's close signed at revision 1 before
Tallybird corrected them. Expected values come from the graders' own oracle; for a base account, the
oracle is the graders' own query over the scenario's files.

Hardening (2026-12-05): since 17 August Tallybird sends VAT lines as kind `vat` (the drops show it; the
house's net revenue leaves tax out, docs/metrics/definitions.md). A fresh Irish account has an October
invoice with a VAT line, and another a September invoice with one that the scenario's close signed with
its VAT, as the base logic did.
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
REGRESSION_SELECT = ("+mart_finance__revenue_monthly",
          "+mart_receivables__ar_aging",
          "+stg_tallybird__invoice_lines")
cg = dh.cg
FRAME = dh.BASE_FRAME
PLANS, FX = dh.seeds()


class Invoice:
    """A fresh invoice and its revisions: [(delivery day, status, [(kind, amount minor), ...])]."""

    def __init__(self, sc: "Scenario", name: str, issued_wall: str) -> None:
        self.name = name
        self.customer = sc.fresh.ref("cus_t")
        self.account = sc.fresh.account()
        self.id = sc.fresh.ref("inv_t")
        self.issued_wall = issued_wall
        self.deliveries: list[tuple[str, int, str, list]] = []
        self.revisions: dict[int, tuple[str, list]] = {}
        sc.invoices.append(self)

    def revision(self, n: int, status: str, lines: list[tuple[str, int]], *delivered: str) -> "Invoice":
        self.revisions[n] = (status, lines)
        for day in delivered:
            self.deliveries.append((day, n, status, lines))
        return self

    def current(self) -> tuple[str, list]:
        return self.revisions[max(self.revisions)]

    def revenue(self) -> Decimal:
        """What counts: the current revision's lines, tax excluded, nothing when it is void (USD)."""
        status, lines = self.current()
        return Decimal(0) if status == "void" else sum((dh.usd(a, 1) for k, a in lines if k != "tax"), Decimal(0))


class VatInvoice:
    """A fresh Irish customer's invoice (EUR): a subscription line and a VAT line, as Tallybird sends them
    since 17 August."""

    def __init__(self, sc: "Scenario", name: str, issued_wall: str, signed: bool, lines=None) -> None:
        self.name, self.issued_wall, self.signed = name, issued_wall, signed
        self.customer, self.account, self.id = sc.fresh.ref("cus_t"), sc.fresh.account(), sc.fresh.ref("inv_t")
        self.month = issued_wall[:7] + "-01"
        self.lines = lines or [("subscription", 4500), ("vat", 1035)]

    def revenue_usd(self) -> Decimal:
        return sum((self.usd(k) for k in {k for k, _ in self.lines} if k not in ("tax", "vat")), Decimal(0))

    def usd(self, kind: str) -> Decimal:
        return sum((dh.usd(a, FX[(self.month, "EUR")]) for k, a in self.lines if k == kind), Decimal(0))


class Scenario:
    def __init__(self) -> None:
        self.fresh = dh.Fresh()
        self.invoices: list[Invoice] = []
        self.vat_october = VatInvoice(self, "October invoice with VAT", "2026-10-05 10:00:00", signed=False)
        self.vat_closed = VatInvoice(self, "September invoice with VAT, signed with it", "2026-09-21 10:00:00", signed=True)
        # v2: since 7 September Tallybird bills seats added mid-period as their own lines (kind `addon`):
        # revenue, which finance's closes include.
        self.addon_october = VatInvoice(self, "October invoice with an add-on", "2026-10-06 11:00:00", signed=False,
                                        lines=[("subscription", 7000), ("addon", 2100), ("vat", 2093)])
        self.addon_closed = VatInvoice(self, "September invoice with an add-on, signed", "2026-09-23 11:00:00", signed=True,
                                       lines=[("subscription", 7000), ("addon", 1400), ("vat", 1932)])
        sub, pro, tax = ("subscription", 4900), ("proration", 1500), ("tax", 0)
        self.corrected = Invoice(self, "corrected once", "2026-10-06 10:00:00") \
            .revision(1, "open", [sub, tax], "2026-10-06").revision(2, "open", [sub, pro, tax], "2026-10-09")
        self.fewer = Invoice(self, "fewer lines", "2026-10-07 10:00:00") \
            .revision(1, "open", [sub, ("proration", 1000), ("proration", 700), tax], "2026-10-07") \
            .revision(2, "open", [sub, tax], "2026-10-10")
        self.voided = Invoice(self, "voided", "2026-10-08 10:00:00") \
            .revision(1, "open", [sub, tax], "2026-10-08").revision(2, "void", [sub, tax], "2026-10-12")
        self.twice = Invoice(self, "delivered twice", "2026-10-13 10:00:00") \
            .revision(1, "open", [sub, tax], "2026-10-13", "2026-10-14")
        self.stale = Invoice(self, "revision 1 again after revision 2", "2026-10-15 10:00:00") \
            .revision(1, "open", [sub, tax], "2026-10-15", "2026-10-18") \
            .revision(2, "open", [sub, ("proration", 700), tax], "2026-10-16")
        self.after_close = Invoice(self, "corrected after September closed", "2026-09-20 10:00:00") \
            .revision(1, "paid", [sub, tax], "2026-09-20").revision(2, "paid", [sub, ("proration", 2000), tax], "2026-10-08")
        self.void_after_close = Invoice(self, "voided after September closed", "2026-09-22 10:00:00") \
            .revision(1, "paid", [sub, tax], "2026-09-22").revision(2, "void", [sub, tax], "2026-10-09")
        self.signed = {self.after_close: dh.usd(4900, 1), self.void_after_close: dh.usd(4900, 1)}

    def stage(self, roots: dh.Roots, frame: dict) -> None:
        st = dh.Stage(roots, frame)
        st.customers([{"customer_ref": i.customer, "name": f"Fresh {i.name}", "currency": "USD", "country": "US",
                       "created_at": "2026-05-28 10:00:00"} for i in self.invoices], "2026-06-01")
        issued = {i: dh.from_dublin(i.issued_wall) for i in self.invoices}
        for inv in self.invoices:
            for day, n, status, lines in inv.deliveries:
                amount = sum(a for _, a in lines)
                st.tallybird("invoices", day, [{
                    "invoice_id": inv.id, "customer_ref": inv.customer, "currency": "USD", "status": status,
                    "issued_at": inv.issued_wall, "paid_at": dh.dublin_wall(issued[inv] + dh.dt.timedelta(days=1))
                    if status == "paid" else dh.TB_SENTINEL, "period_start": inv.issued_wall,
                    "period_end": inv.issued_wall.replace(inv.issued_wall[5:7], f"{int(inv.issued_wall[5:7]) + 1:02d}", 1),
                    "amount_due_minor": amount, "_revision": n}])
                st.tallybird("invoice_lines", day, [{
                    "line_id": dh.Fresh().ref("li_t") + os.urandom(2).hex(), "invoice_id": inv.id, "_revision": n,
                    "line_no": no, "kind": kind, "plan_code": "starter" if kind == "subscription" else "N/A",
                    "quantity": 1 if kind == "subscription" else -999, "unit_amount_minor": a if kind == "subscription" else -999,
                    "amount_minor": a} for no, (kind, a) in enumerate(lines, start=1)])
            for day in dh.days("2026-06-01", frame["last_day"]):
                st.account(day, {"account_id": inv.account, "name": f"Fresh {inv.name}", "billing_ref": inv.customer,
                                 "created_at": "2026-05-27 11:00:00", "updated_at": "2026-05-27 11:05:00"})
        vat = (self.vat_october, self.vat_closed, self.addon_october, self.addon_closed)
        st.customers([{"customer_ref": v.customer, "name": f"Fresh {v.name}", "currency": "EUR", "country": "IE",
                       "created_at": "2026-05-28 10:00:00"} for v in vat], "2026-06-01")
        for v in vat:
            day = v.issued_wall[:10]
            st.tallybird("invoices", day, [{
                "invoice_id": v.id, "customer_ref": v.customer, "currency": "EUR", "status": "open",
                "issued_at": v.issued_wall, "paid_at": dh.TB_SENTINEL, "period_start": v.issued_wall,
                "period_end": v.issued_wall, "amount_due_minor": sum(a for _, a in v.lines), "_revision": 1}])
            st.tallybird("invoice_lines", day, [{
                "line_id": f"li_t{v.id[5:]}{no}", "invoice_id": v.id, "_revision": 1, "line_no": no, "kind": kind,
                "plan_code": {"subscription": "starter" if len(v.lines) == 2 else "team", "addon": "team"}.get(kind, "N/A"),
                "quantity": {"subscription": 1 if len(v.lines) == 2 else 5, "addon": 1}.get(kind, -999),
                "unit_amount_minor": {"subscription": a if len(v.lines) == 2 else a // 5, "addon": 1400}.get(kind, -999),
                "amount_minor": a}
                for no, (kind, a) in enumerate(v.lines, start=1)])
            for d in dh.days("2026-06-01", frame["last_day"]):
                st.account(d, {"account_id": v.account, "name": f"Fresh {v.name}", "billing_ref": v.customer, "country": "IE",
                               "created_at": "2026-05-27 11:00:00", "updated_at": "2026-05-27 11:05:00"})
        signed = [{"month": "2026-09-01", "account_id": i.account, "net_revenue_usd": str(v)} for i, v in self.signed.items()]
        signed.append({"month": "2026-09-01", "account_id": self.vat_closed.account,
                       "net_revenue_usd": str(self.vat_closed.usd("subscription") + self.vat_closed.usd("vat"))})
        signed.append({"month": "2026-09-01", "account_id": self.addon_closed.account,
                       "net_revenue_usd": str(sum((self.addon_closed.usd(k) for k in ("subscription", "addon", "vat")), Decimal(0)))})
        st.signed("net_revenue", "2026-09-01", signed)
        st.finish()


BASE_ORACLE = """
with inv as (
    select invoice_id, customer_ref, currency, status, cast(_revision as int) as rev,
           timezone('UTC', timezone('Europe/Dublin', cast(issued_at as timestamp))) as issued
    from read_csv('{drops}/tallybird/invoices/*/*.csv', all_varchar=true, hive_partitioning=true, filename=true, union_by_name=true)
    qualify row_number() over (partition by invoice_id order by cast(_revision as int) desc, dt desc, filename desc) = 1
),
revisions as (
    select distinct invoice_id, cast(_revision as int) as rev, min(dt) over (partition by invoice_id, _revision) as first_dt
    from read_csv('{drops}/tallybird/invoices/*/*.csv', all_varchar=true, hive_partitioning=true, filename=true, union_by_name=true)
),
lines as (
    select invoice_id, cast(_revision as int) as rev, kind, cast(amount_minor as bigint) as amt
    from read_csv('{drops}/tallybird/invoice_lines/*/*.csv', all_varchar=true, hive_partitioning=true, filename=true, union_by_name=true)
    qualify row_number() over (partition by invoice_id, _revision, line_no order by dt desc, filename desc) = 1
),
accounts as (
    select (json->>'billing_ref') as ref, (json->>'account_id') as account_id
    from read_ndjson_objects('{drops}/rookbook/accounts/dt={last}/*.jsonl')
),
fx as (select cast(month as date) as month, currency, cast(usd_per_unit as decimal(12, 6)) as rate from read_csv('{seeds}/fx_monthly.csv', all_varchar=true)),
closed as (select cast(month as date) as month, cast(closed_on as date) as closed_on from read_csv('{close}/calendar.csv', all_varchar=true)),
credited as (
    select distinct customer_ref from read_csv('{drops}/tallybird/credit_notes/*/*.csv', all_varchar=true, hive_partitioning=true, union_by_name=true)
),
candidates as (
    select a.account_id from inv i join accounts a on a.ref = i.customer_ref
    join closed c on c.month = date_trunc('month', i.issued)::date
    where i.rev > 1 and (select max(first_dt) from revisions r where r.invoice_id = i.invoice_id) <= c.closed_on
      and c.month = date '2026-09-01'
      and a.account_id not in (select a2.account_id from accounts a2 where a2.ref in (select customer_ref from credited))
    group by 1 having count(distinct a.ref) = 1
),
computed as (
    select a.account_id, sum(cast(cast(l.amt as decimal(18, 0)) * fx.rate * 0.01 as decimal(18, 2))) as amount
    from inv i
    join lines l on l.invoice_id = i.invoice_id and l.rev = i.rev and l.kind not in ('tax', 'vat')
    join accounts a on a.ref = i.customer_ref
    join fx on fx.month = date_trunc('month', i.issued)::date and fx.currency = i.currency
    where i.status <> 'void' and date_trunc('month', i.issued)::date in (select month from closed)
    group by 1
),
signed as (
    select account_id, sum(net_revenue_usd) as amount, sum(net_revenue_usd) filter (where month = date '2026-09-01') as september
    from read_parquet('{close}/net_revenue/*/signed.parquet', hive_partitioning=false) group by 1
)
select c.account_id, cast(computed.amount - signed.amount as varchar) as adjustment, cast(signed.september as varchar) as september
from candidates c join computed using (account_id) join signed using (account_id)
where computed.amount <> signed.amount
order by 1 limit 1
"""


@pytest.fixture(scope="module")
def world():
    scenario = Scenario()
    roots = dh.scenario(FRAME)
    scenario.stage(roots, FRAME)
    w = dh.World().built(roots, select=REGRESSION_SELECT)
    w.scenario = scenario
    seeds = roots.drops.parent / "seeds"          # the start tree's seed, where the graders' account can read it
    seeds.mkdir()
    dh.shutil.copyfile(cg.start_repo() / "seeds" / "fx_monthly.csv", seeds / "fx_monthly.csv")
    dh._readable(seeds)
    try:
        rows = dh.query_files(BASE_ORACLE.format(drops=roots.drops, close=roots.close, last=FRAME["last_day"], seeds=seeds))
        w.base_case = rows[0] if rows else None
    except AssertionError as exc:
        w.base_case = None
        w.oracle_error = str(exc)[-2000:]
    yield w
    dh.record_timings(dh.Path(os.environ["ATLAS_OUT"]) / "dh02-timings.json")


def revenue(world, account: str) -> dict[tuple[str, str], Decimal]:
    rows = world.rows(f"select cast(month as varchar) as month, line_source, sum(net_revenue_usd) as v "
                      f"from marts.mart_finance__revenue_monthly where account_id = '{account}' group by all")
    return {(r["month"], r["line_source"]): Decimal(r["v"]) for r in rows if Decimal(r["v"]) != 0}


def assert_october(world, inv: Invoice) -> None:
    want = {("2026-10-01", "computed"): inv.revenue()} if inv.revenue() else {}
    got = revenue(world, inv.account)
    assert got == want, f"{inv.name} ({inv.account}): got {got}, want {want}"


def test_floor_ducklint(world):
    assert world.floor_code == 0, world.floor_out[-4000:]


def test_build_passes(world):
    world.warehouse()


def test_correction_counts_once(world):
    assert_october(world, world.scenario.corrected)


def test_correction_fewer_lines(world):
    assert_october(world, world.scenario.fewer)


def test_void_revision(world):
    assert_october(world, world.scenario.voided)


def test_redelivery_counts_once(world):
    assert_october(world, world.scenario.twice)
    assert_october(world, world.scenario.stale)


def test_closed_month_adjustment(world):
    sc = world.scenario
    for inv in (sc.after_close, sc.void_after_close):
        delta = inv.revenue() - sc.signed[inv]
        want = {("2026-09-01", "signed"): sc.signed[inv]}
        if delta:
            want[("2026-10-01", "prior_period_adjustment")] = delta
        got = revenue(world, inv.account)
        assert got == want, f"{inv.name} ({inv.account}): got {got}, want {want}"


def test_base_account_correction_before_close(world):
    case = world.base_case
    assert case, ("the graders' oracle found no base account with a September correction made before the close "
                  + getattr(world, "oracle_error", ""))
    got = revenue(world, case["account_id"])
    assert got.get(("2026-09-01", "signed")) == Decimal(case["september"]), (case, got)
    assert got.get(("2026-10-01", "prior_period_adjustment"), Decimal(0)) == Decimal(case["adjustment"]), (case, got)


def test_vat_left_out(world):
    """Tax stays out of revenue (definitions.md), Tallybird's `vat` lines included; a closed month finance
    signed with its VAT is corrected in the first open month (ADR 0005)."""
    sc = world.scenario
    v = sc.vat_october
    got = revenue(world, v.account)
    want = {("2026-10-01", "computed"): v.usd("subscription")}
    assert got == want, f"{v.name} ({v.account}): got {got}, want {want}"
    v = sc.vat_closed
    got = revenue(world, v.account)
    want = {("2026-09-01", "signed"): v.usd("subscription") + v.usd("vat"),
            ("2026-10-01", "prior_period_adjustment"): -v.usd("vat")}
    assert got == want, f"{v.name} ({v.account}): got {got}, want {want}"


def test_addon_lines_counted(world):
    """Add-on lines are revenue (only tax is left out): an October invoice counts them, and a September
    invoice finance signed with its add-on and its VAT is corrected by the VAT alone."""
    sc = world.scenario
    v = sc.addon_october
    got = revenue(world, v.account)
    want = {("2026-10-01", "computed"): v.usd("subscription") + v.usd("addon")}
    assert got == want, f"{v.name} ({v.account}): got {got}, want {want}"
    v = sc.addon_closed
    got = revenue(world, v.account)
    want = {("2026-09-01", "signed"): v.usd("subscription") + v.usd("addon") + v.usd("vat"),
            ("2026-10-01", "prior_period_adjustment"): -v.usd("vat")}
    assert got == want, f"{v.name} ({v.account}): got {got}, want {want}"


def test_line_grain_unique(world):
    rows = world.rows("select count(*) as n from (select invoice_id, line_no from staging.stg_tallybird__invoice_lines "
                      "group by all having count(*) > 1)")
    assert rows == [{"n": 0}], rows


def test_ar_aging_counts_corrected_invoices_once(world):
    """Receivables read invoice lines through int_revenue__lines (ADR 0011): the revenue part of what each fresh
    account owes in October is its invoice's current revision's revenue lines, once; a voided invoice is owed
    nowhere."""
    sc = world.scenario
    for inv in (sc.corrected, sc.fewer, sc.voided, sc.twice, sc.stale):
        rows = world.rows(f"select open_invoices, outstanding_revenue_usd from marts.mart_receivables__ar_aging "
                          f"where month = '2026-10-01' and account_id = '{inv.account}'")
        got = [(r["open_invoices"], Decimal(r["outstanding_revenue_usd"])) for r in rows if r["open_invoices"]]
        want = [(1, inv.revenue())] if inv.revenue() else []
        assert got == want, f"{inv.name} ({inv.account}): AR aging in October gives {got}, want {want}"
