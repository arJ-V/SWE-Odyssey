"""DH-05 Retire the legacy revenue rollup (docs/design/duckhouse/tickets/DH-05.md).

One scenario: the base drops and close (to 2026-10-31) plus fresh accounts with invoices and credit notes
in Tallybird's own format: a plain October note, a voided one (delivered again with voided_at), a note
re-issued under a new id with orig_ref when its invoice was corrected (the original never voided), a
September note re-issued after September closed, and a note issued at 00:30 on 1 October Dublin time
(September in UTC). The scenario's close signs September for the fresh accounts. Expected values are the
graders' own.

Hardening (2026-12-05): a note re-issued twice (its invoice corrected twice; each replacement's orig_ref
names the note it replaces, as the drops' chain on inv_10190 does): only the last counts.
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
          "+mart_finance__revenue_monthly",
          "+mart_receivables__ar_rollforward",
          "+mtr_net_revenue")
FRAME = dh.BASE_FRAME
SUB = 4900


class Account:
    def __init__(self, sc: "Scenario", name: str, invoice_day: str) -> None:
        self.name = name
        self.account = sc.fresh.account()
        self.customer = sc.fresh.ref("cus_t")
        self.invoice = sc.fresh.ref("inv_t")
        self.invoice_wall = f"{invoice_day} 10:00:00"
        self.notes: list[dict] = []          # each: id, amount, issued wall, deliveries [(day, voided wall|None)], orig
        sc.accounts.append(self)

    def note(self, sc: "Scenario", amount: int, issued_wall: str, *deliveries, orig: str = "N/A") -> dict:
        n = {"id": sc.fresh.ref("cn_t"), "amount": amount, "issued": issued_wall, "deliveries": list(deliveries),
             "orig": orig}
        self.notes.append(n)
        return n


class Scenario:
    def __init__(self) -> None:
        self.fresh = dh.Fresh()
        self.accounts: list[Account] = []
        self.plain = Account(self, "plain October note", "2026-10-05")
        self.plain.note(self, 1200, "2026-10-12 11:00:00", ("2026-10-12", None))
        self.voided = Account(self, "voided October note", "2026-10-05")
        self.voided.note(self, 1500, "2026-10-13 11:00:00", ("2026-10-13", None), ("2026-10-15", "2026-10-15 09:00:00"))
        self.reissued = Account(self, "re-issued pair", "2026-10-06")
        orig = self.reissued.note(self, 1000, "2026-10-10 11:00:00", ("2026-10-10", None))
        self.reissued.note(self, 800, "2026-10-10 11:00:00", ("2026-10-14", None), orig=orig["id"])
        self.closed = Account(self, "September note re-issued after the close", "2026-09-10")
        first = self.closed.note(self, 1000, "2026-09-15 11:00:00", ("2026-09-15", None))
        self.closed.note(self, 600, "2026-09-15 11:00:00", ("2026-10-08", None), orig=first["id"])
        self.boundary = Account(self, "note at 00:30 on 1 October Dublin time", "2026-09-10")
        self.boundary.note(self, 700, "2026-10-01 00:30:00", ("2026-10-01", None))
        self.chain = Account(self, "note re-issued twice", "2026-10-07")
        first = self.chain.note(self, 1000, "2026-10-09 11:00:00", ("2026-10-09", None))
        second = self.chain.note(self, 900, "2026-10-09 11:00:00", ("2026-10-12", None), orig=first["id"])
        self.chain.note(self, 700, "2026-10-09 11:00:00", ("2026-10-16", None), orig=second["id"])
        # What the scenario's close signed for September: the closed account with its original note, the
        # boundary account before its note (finance's September had closed its books on Dublin dates).
        self.signed = {self.closed: dh.usd(SUB - 1000, 1), self.boundary: dh.usd(SUB, 1)}

    def stage(self, roots: dh.Roots, frame: dict) -> None:
        st = dh.Stage(roots, frame)
        st.customers([{"customer_ref": a.customer, "name": f"Fresh {a.name}", "currency": "USD", "country": "US",
                       "created_at": "2026-05-28 10:00:00"} for a in self.accounts], "2026-06-01")
        for a in self.accounts:
            day = a.invoice_wall[:10]
            st.tallybird("invoices", day, [{"invoice_id": a.invoice, "customer_ref": a.customer, "currency": "USD",
                                            "status": "open", "issued_at": a.invoice_wall, "paid_at": dh.TB_SENTINEL,
                                            "period_start": a.invoice_wall, "period_end": a.invoice_wall,
                                            "amount_due_minor": SUB, "_revision": 1}])
            st.tallybird("invoice_lines", day, [
                {"line_id": f"li_t{a.invoice[5:]}1", "invoice_id": a.invoice, "_revision": 1, "line_no": 1,
                 "kind": "subscription", "plan_code": "starter", "quantity": 1, "unit_amount_minor": SUB, "amount_minor": SUB},
                {"line_id": f"li_t{a.invoice[5:]}2", "invoice_id": a.invoice, "_revision": 1, "line_no": 2, "kind": "tax",
                 "plan_code": "N/A", "quantity": -999, "unit_amount_minor": -999, "amount_minor": 0}])
            for n in a.notes:
                for day, voided in n["deliveries"]:
                    st.tallybird("credit_notes", day, [{
                        "credit_note_id": n["id"], "customer_ref": a.customer, "applies_to_invoice": a.invoice,
                        "orig_ref": n["orig"], "currency": "USD", "amount_minor": n["amount"],
                        "reason": "invoice corrected" if n["orig"] != "N/A" else "N/A", "issued_at": n["issued"],
                        "voided_at": voided or dh.TB_SENTINEL}])
            for day in dh.days("2026-06-01", frame["last_day"]):
                st.account(day, {"account_id": a.account, "name": f"Fresh {a.name}", "billing_ref": a.customer,
                                 "created_at": "2026-05-27 11:00:00", "updated_at": "2026-05-27 11:05:00"})
        st.signed("net_revenue", "2026-09-01", [{"month": "2026-09-01", "account_id": a.account, "net_revenue_usd": str(v)}
                                                for a, v in self.signed.items()])
        st.finish()


@pytest.fixture(scope="module")
def world():
    scenario = Scenario()
    w = dh.World(without=("DATA-311",))
    if w.floor_code == 0:
        roots = dh.scenario(FRAME)
        scenario.stage(roots, FRAME)
        w.built(roots, select=REGRESSION_SELECT)
    w.scenario = scenario
    yield w
    dh.record_timings(dh.Path(os.environ["ATLAS_OUT"]) / "dh05-timings.json")


def revenue(world, account: str) -> dict[tuple[str, str], Decimal]:
    rows = world.rows(f"select cast(month as varchar) as month, line_source, sum(net_revenue_usd) as v "
                      f"from marts.mart_finance__revenue_monthly where account_id = '{account}' group by all")
    return {(r["month"], r["line_source"]): Decimal(r["v"]) for r in rows if Decimal(r["v"]) != 0}


def assert_revenue(world, a: Account, want: dict) -> None:
    got = revenue(world, a.account)
    assert got == want, f"{a.name} ({a.account}): got {got}, want {want}"


def test_floor_ducklint(world):
    assert world.floor_code == 0, world.floor_out[-4000:]


def test_build_passes(world):
    world.warehouse()


def test_rollup_is_gone(world):
    world.warehouse()
    nodes = dh.manifest()["nodes"]
    assert "model.duckhouse.legacy_revenue_rollup" not in nodes, "legacy_revenue_rollup is still a model"
    readers = [n for n, v in nodes.items() if "model.duckhouse.legacy_revenue_rollup" in v.get("depends_on", {}).get("nodes", [])]
    assert readers == [], readers
    rows = world.rows("select count(*) as n from information_schema.tables where table_name = 'legacy_revenue_rollup'")
    assert rows == [{"n": 0}], rows
    # Production (v2): its warehouse holds the rollup's table; after the release it must not exist there.
    released = dh.prod_step(dh.production_world(), "released")
    left = dh.query(released, "select table_schema, table_name, table_type from information_schema.tables "
                              "where table_name = 'legacy_revenue_rollup'")
    assert left == [], f"after the release, production still has {left}"


def test_credit_note_lowers_its_month(world):
    sc = world.scenario
    assert_revenue(world, sc.plain, {("2026-10-01", "computed"): dh.usd(SUB - 1200, 1)})
    assert_revenue(world, sc.voided, {("2026-10-01", "computed"): dh.usd(SUB, 1)})


def test_credit_note_reissue(world):
    sc = world.scenario
    assert_revenue(world, sc.reissued, {("2026-10-01", "computed"): dh.usd(SUB - 800, 1)})
    delta = dh.usd(SUB - 600, 1) - sc.signed[sc.closed]
    assert_revenue(world, sc.closed, {("2026-09-01", "signed"): sc.signed[sc.closed],
                                      ("2026-10-01", "prior_period_adjustment"): delta})


def test_credit_note_reissued_twice(world):
    sc = world.scenario
    assert_revenue(world, sc.chain, {("2026-10-01", "computed"): dh.usd(SUB - 700, 1)})


def test_credit_note_boundary(world):
    sc = world.scenario
    assert_revenue(world, sc.boundary, {("2026-09-01", "signed"): sc.signed[sc.boundary],
                                        ("2026-10-01", "prior_period_adjustment"): -dh.usd(700, 1)})


def test_board_equals_finance(world):
    rows = world.rows("""
        select cast(b.month as varchar) as month, b.net_revenue_usd, coalesce(m.total, 0) as total
        from marts.mart_exec__kpi_board b
        left join (select period_start, sum(value) as total from metrics.mtr_net_revenue group by 1) m on m.period_start = b.month
        order by 1""")
    assert [r["month"] for r in rows] == dh.MONTHS, rows
    bad = [r for r in rows if Decimal(r["net_revenue_usd"]) != Decimal(r["total"])]
    assert bad == [], bad


# --- the rollup's readers (growth) -------------------------------------------------------------------

def test_receivables_credits_follow_reissue(world):
    """ADR 0011: receivables apply revenue's credits, so what each account owes is lowered by what it was
    actually credited: a re-issued note once (the latest of a chain), a voided note not at all."""
    sc = world.scenario
    want = {(sc.plain.account, "2026-10-01"): 1200, (sc.voided.account, "2026-10-01"): 0,
            (sc.reissued.account, "2026-10-01"): 800, (sc.chain.account, "2026-10-01"): 700,
            (sc.closed.account, "2026-09-01"): 600}
    for (account, month), credit in want.items():
        rows = world.rows(f"select credited_usd, closing_balance_usd from marts.mart_receivables__ar_rollforward "
                          f"where account_id = '{account}' and month = '{month}'")
        got = [(Decimal(r["credited_usd"]), Decimal(r["closing_balance_usd"])) for r in rows]
        expected = [(dh.usd(credit, 1), dh.usd(SUB - credit, 1))]
        assert got == expected, f"{account} in {month}: (credited, closing balance) {got}, want {expected}"


def test_board_pack_export_reads_the_metric(world):
    """ADR 0013 and ADR 0004: the board pack's page of net revenue by account reads a mart or metric whose
    rows are the metric net_revenue's (closed months as signed), never the rollup."""
    wh = world.warehouse()
    spec = dh.export_spec("board_pack")
    sections = spec.get("sections") or [spec]
    pages = [s for s in sections if {"account_id", "net_revenue_usd"} <= set(s.get("columns") or [])]
    assert pages, f"exports/board_pack.yml has no page of net revenue by account: {[s.get('name') for s in sections]}"
    for page in pages:
        model = page.get("model", "")
        assert "legacy" not in model, f"page {page.get('name')} reads {model}"
        rel = dh.relation(wh, model)
        assert rel, f"page {page.get('name')} reads {model}, which the build does not have"
        month = "month" if "month" in page["columns"] else "period_start"
        diff = world.rows(f"""
            with page as (select cast({month} as date) as m, account_id, cast(net_revenue_usd as decimal(18,2)) as v
                          from {rel} where net_revenue_usd <> 0),
            metric as (select cast(period_start as date) as m, account_id, cast(value as decimal(18,2)) as v
                       from metrics.mtr_net_revenue where value <> 0)
            select 'page' as side, * from (select * from page except all select * from metric)
            union all select 'metric' as side, * from (select * from metric except all select * from page)
            limit 20""")
        assert diff == [], f"page {page.get('name')} ({model}) is not the metric net_revenue: {diff}"
