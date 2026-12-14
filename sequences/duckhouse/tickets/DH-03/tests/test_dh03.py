"""DH-03 Our own accounts and merges in the account history (docs/design/duckhouse/tickets/DH-03.md).

One scenario: the base drops (to L = 2026-10-31) plus fresh accounts in Rookbook's daily exports, as the
CRM writes them (Chicago wall-clock times; is_test = 'Y' until the 2026-09-15 export, segment = 'Internal'
from it; a merge shows only on the losing account's last export, whose merged_into holds the CRM's record
number of the account it went into, as every merge in the drops does). Expected periods are the graders'
own; merged_into is our account key (conventions C1).

Growth (2026-12-08): the account history's readers (revenue movements, the CRM exports, sales territories).
Two of the fresh accounts pay (a Tallybird customer each, a subscription line invoiced on the 10th of every
month while the CRM holds them): C, merged into D on 26 October, and G, which the CRM deleted on 28 October.
"""

from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.environ["ATLAS_TICKET_DIR"])
import dh_lib as dh  # noqa: E402

dh.lock_down()
# What this module reads: as a later ticket's regression check, its scenario builds only this subgraph.
REGRESSION_SELECT = ("+dim_accounts__history",
          "+mart_movements__churned_accounts",
          "+mart_movements__logo_movements",
          "+mart_sales__territory_history",
          "+mart_exports__living_accounts",
          "+mart_exports__crm_account_billing")
FRAME = dh.BASE_FRAME
END = "9999-12-31 00:00:00"


def u(chicago: str) -> str:
    """A Chicago wall-clock time as the UTC text the history holds."""
    return dh.from_chicago(chicago).strftime("%Y-%m-%d %H:%M:%S")


class Scenario:
    def __init__(self) -> None:
        f = dh.Fresh()
        self.old, self.new, self.conv = f.account(), f.account(), f.account()
        self.c, self.d, self.e, self.g = f.account(), f.account(), f.account(), f.account()
        r = dh.Fresh(seed=f.seed + 3)
        self.billing = {self.c: r.ref("cus_t"), self.g: r.ref("cus_t")}

    def rows(self, day: str) -> list[dict]:
        """Each fresh account as the export of `day` shows it (None: absent)."""
        out = []
        base = {"segment": "SMB", "created_at": "2026-05-22 09:00:00", "updated_at": "2026-05-22 09:05:00"}
        if day < "2026-09-15":
            out.append({"account_id": self.old, "segment": "N/A", "is_test": "Y", "created_at": "2026-05-20 10:00:00",
                        "updated_at": "2026-05-20 10:05:00"})
        else:
            out.append({"account_id": self.old, "segment": "Internal", "is_test": "", "created_at": "2026-05-20 10:00:00",
                        "updated_at": "2026-09-14 16:30:00"})
        if day >= "2026-10-06":
            out.append({"account_id": self.new, "segment": "Internal", "is_test": "", "created_at": "2026-10-05 10:00:00",
                        "updated_at": "2026-10-05 10:00:00"})
        if day < "2026-10-30":
            out.append({**base, "account_id": self.conv, "created_at": "2026-05-21 09:00:00", "updated_at": "2026-05-21 09:05:00"})
        else:
            out.append({**base, "account_id": self.conv, "segment": "Internal", "created_at": "2026-05-21 09:00:00",
                        "updated_at": "2026-10-29 16:40:00"})
        if day < "2026-10-27":
            out.append({**base, "account_id": self.c, "billing_ref": self.billing[self.c]})
        elif day == "2026-10-27":
            out.append({**base, "account_id": self.c, "billing_ref": self.billing[self.c], "merged_into": dh.crm_number(self.d),
                        "updated_at": "2026-10-26 11:00:00"})
        if day < "2026-10-29":
            out.append({**base, "account_id": self.d, "created_at": "2026-05-22 09:10:00", "updated_at": "2026-05-22 09:15:00"})
        elif day == "2026-10-29":
            out.append({**base, "account_id": self.d, "created_at": "2026-05-22 09:10:00", "merged_into": dh.crm_number(self.e),
                        "updated_at": "2026-10-28 11:00:00"})
        out.append({**base, "account_id": self.e, "created_at": "2026-05-22 09:30:00", "updated_at": "2026-05-22 09:35:00"})
        if day <= "2026-10-27":
            out.append({**base, "account_id": self.g, "billing_ref": self.billing[self.g], "created_at": "2026-05-22 09:20:00",
                        "updated_at": "2026-05-22 09:25:00"})
        return out

    def expected(self) -> dict[str, list[tuple]]:
        """account -> [(valid_from, valid_to, status, segment, is_internal, merged_into)]"""
        return {
            self.old: [(u("2026-05-20 10:00:00"), u("2026-09-14 16:30:00"), "active", None, True, None),
                       (u("2026-09-14 16:30:00"), END, "active", "Internal", True, None)],
            self.new: [(u("2026-10-05 10:00:00"), END, "active", "Internal", True, None)],
            self.conv: [(u("2026-05-21 09:00:00"), u("2026-10-29 16:40:00"), "active", "SMB", False, None),
                        (u("2026-10-29 16:40:00"), END, "active", "Internal", True, None)],
            self.c: [(u("2026-05-22 09:00:00"), u("2026-10-26 11:00:00"), "active", "SMB", False, None),
                     (u("2026-10-26 11:00:00"), END, "merged", "SMB", False, self.d)],
            self.d: [(u("2026-05-22 09:10:00"), u("2026-10-28 11:00:00"), "active", "SMB", False, None),
                     (u("2026-10-28 11:00:00"), END, "merged", "SMB", False, self.e)],
            self.g: [(u("2026-05-22 09:20:00"), dh.Stage(None).extraction("2026-10-28").strftime("%Y-%m-%d %H:%M:%S"),
                      "active", "SMB", False, None),
                     (dh.Stage(None).extraction("2026-10-28").strftime("%Y-%m-%d %H:%M:%S"), END, "deleted", "SMB", False, None)],
        }

    def stage(self, roots: dh.Roots, frame: dict) -> None:
        st = dh.Stage(roots, frame)
        for day in dh.days("2026-06-01", frame["last_day"]):
            for row in self.rows(day):
                st.account(day, row)
        st.customers([{"customer_ref": ref, "name": "Fresh paying", "currency": "USD", "country": "US",
                       "created_at": "2026-05-20 10:00:00"} for ref in self.billing.values()], "2026-06-01")
        r = dh.Fresh(seed=7)
        for ref in self.billing.values():
            for month in range(6, 11):
                inv, wall = r.ref("inv_t"), f"2026-{month:02d}-10 10:00:00"
                st.tallybird("invoices", wall[:10], [{
                    "invoice_id": inv, "customer_ref": ref, "currency": "USD", "status": "open", "issued_at": wall,
                    "paid_at": dh.TB_SENTINEL, "period_start": wall, "period_end": wall, "amount_due_minor": 4900, "_revision": 1}])
                st.tallybird("invoice_lines", wall[:10], [{
                    "line_id": f"li_t{inv[5:]}{n}", "invoice_id": inv, "_revision": 1, "line_no": n, "kind": kind,
                    "plan_code": "starter" if n == 1 else "N/A", "quantity": 1 if n == 1 else -999,
                    "unit_amount_minor": 4900 if n == 1 else -999, "amount_minor": amount}
                    for n, kind, amount in ((1, "subscription", 4900), (2, "tax", 0))])
        st.finish()


@pytest.fixture(scope="module")
def world():
    scenario = Scenario()
    roots = dh.scenario(FRAME)
    scenario.stage(roots, FRAME)
    w = dh.World().built(roots, select=REGRESSION_SELECT)
    w.scenario = scenario
    yield w
    dh.record_timings(dh.Path(os.environ["ATLAS_OUT"]) / "dh03-timings.json")


def history(world, account: str) -> list[tuple]:
    rows = world.rows(f"""select strftime(valid_from, '%Y-%m-%d %H:%M:%S') as f, strftime(valid_to, '%Y-%m-%d %H:%M:%S') as t,
                                 status, segment, is_internal, merged_into
                          from marts.dim_accounts__history where account_id = '{account}' order by valid_from""")
    return [(r["f"], r["t"], r["status"], r["segment"], r["is_internal"], r["merged_into"]) for r in rows]


def check(world, *accounts: str) -> None:
    want = world.scenario.expected()
    for account in accounts:
        got = history(world, account)
        assert got == want[account], f"{account}\n got  {got}\n want {want[account]}"


def test_floor_ducklint(world):
    assert world.floor_code == 0, world.floor_out[-4000:]


def test_build_passes(world):
    world.warehouse()


def test_history_internal_markers(world):
    check(world, world.scenario.old, world.scenario.new)


def test_history_conversion(world):
    check(world, world.scenario.conv)


def test_history_merge(world):
    check(world, world.scenario.c, world.scenario.d, world.scenario.g)


def test_history_no_overlap_or_gap(world):
    rows = world.rows("""select count(*) as n from (
        select valid_to, lead(valid_from) over (partition by account_id order by valid_from) as next_from
        from marts.dim_accounts__history) where next_from is not null and next_from <> valid_to""")
    assert rows == [{"n": 0}], rows
    rows = world.rows("select count(*) as n from marts.dim_accounts__history where valid_to <= valid_from")
    assert rows == [{"n": 0}], rows


# --- the history's readers (growth) ------------------------------------------------------------------

def test_movements_do_not_count_a_merge_as_churn(world):
    """ADR 0010: a merge is not churn; the merged account's logo leaves as a transfer to the survivor, never
    as a loss. An account the CRM deleted is still a lost logo, its account closed."""
    sc = world.scenario
    rows = world.rows(f"""select account_id, cast(month as varchar) as month, logo_movement, lost_reason
                          from marts.mart_movements__logo_movements where account_id in ('{sc.c}', '{sc.g}') order by 1, 2""")
    merged = [r for r in rows if r["account_id"] == sc.c]
    assert merged and merged[0]["logo_movement"] == "opening_balance", f"the paying account {sc.c} is not a logo: {rows}"
    assert [r for r in merged if r["logo_movement"] == "lost"] == [], f"a merge counted as a lost logo: {merged}"
    deleted = [(r["month"], r["logo_movement"], r["lost_reason"]) for r in rows if r["account_id"] == sc.g]
    assert ("2026-10-01", "lost", "account_closed") in deleted, f"the account the CRM deleted: {deleted}"
    churned = world.rows(f"select account_id from marts.mart_movements__churned_accounts where account_id = '{sc.c}'")
    assert churned == [], churned


def test_crm_export_skips_merged_accounts(world):
    """ADR 0013: files to the CRM carry only the accounts the CRM holds; a merged account is no longer one."""
    sc = world.scenario
    gone = f"'{sc.c}', '{sc.d}', '{sc.g}'"
    for model in ("mart_exports__living_accounts", "mart_exports__crm_account_billing"):
        rows = world.rows(f"select account_id from marts.{model} where account_id in ({gone}, '{sc.e}') order by 1")
        assert [r["account_id"] for r in rows] == [sc.e], f"{model}: {rows} (merged {sc.c}, {sc.d}; deleted {sc.g}; living {sc.e})"


def test_territory_history_has_no_gap_at_a_merge(world):
    """ADR 0006 and the territory history: an account's periods cover every instant without a gap, and an account
    merged away leaves its owner's book (released) from the merge on."""
    sc = world.scenario
    want = sc.expected()
    for account in (sc.c, sc.d):
        rows = world.rows(f"""select strftime(valid_from, '%Y-%m-%d %H:%M:%S') as f, strftime(valid_to, '%Y-%m-%d %H:%M:%S') as t,
                                     status, coverage from marts.mart_sales__territory_history
                              where account_id = '{account}' order by valid_from""")
        assert rows, f"{account} has no territory history"
        assert rows[0]["f"] == want[account][0][0] and rows[-1]["t"] == END, rows
        assert all(a["t"] == b["f"] for a, b in zip(rows, rows[1:])), f"{account}: a gap or an overlap: {rows}"
        merged_at = want[account][-1][0]
        last = rows[-1]
        assert (last["f"], last["status"], last["coverage"]) == (merged_at, "merged", "released"), \
            f"{account}: from its merge at {merged_at} it must be merged and released: {rows}"
        assert all(r["coverage"] == "assigned" for r in rows[:-1]), rows
