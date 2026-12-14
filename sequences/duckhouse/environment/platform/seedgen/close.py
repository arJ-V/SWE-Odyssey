"""Sign finance's closes for duckhouse (docs/design/duckhouse/SEQUENCE.md, "The vendors' files",
finance close; "Seed data").

    python -I -B close.py <base repository> <drops root> <close root>

For each closed month, in order (June to September, closed on 2026-07-03, 08-05, 09-03 and 10-05):
cut the drops to what had arrived by the close date (a re-sent batch arrives three days after its
partition's date), build the base repository with dbt over that cut and the close so far, and sign, per
account, the month's rows of mart_finance__revenue_monthly: what the base logic computed plus the
adjustments it booked into that month. The build runs every test, so the base reconciles at every close.

Finance's MRR workbook is invoice-based: per account and plan, the subscription lines of the month's
invoices (latest revision, one delivery, not void) at the month's rate; the company's own accounts are
left out; plans are named by the workbook's own codes, from finance's code list
(`reference/plan_codes.csv` in the close: our plan, finance's code and the dates the code is in force).
Finance renumbered its per-seat codes on 2026-09-15 and gave `team`'s old code to `business`; a signature
names every plan by the code in force on the day finance signs it (`signed_on`, a column of every MRR file),
for the whole month. The files sit
beside the revenue files; the base repository does not read them. Finance signed August's MRR a second
time on 2026-09-18 (`mrr/month=2026-08/signed-2.parquet`, a full restatement: a few per-seat rows
corrected, one row withdrawn; after the renumbering, so under the new codes), as docs/vendors/finance-close.md says it does (hardening, DH-06).
"""

from __future__ import annotations

import csv
import datetime as dt
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import duckdb

CLOSES = [("2026-06-01", "2026-07-03"), ("2026-07-01", "2026-08-05"), ("2026-08-01", "2026-09-03"),
          ("2026-09-01", "2026-10-05")]
PROFILE = """\
duckhouse:
  target: close
  outputs:
    close:
      type: duckdb
      path: "{warehouse}"
      threads: 4
      settings:
        TimeZone: UTC
"""
DT = re.compile(r"dt=(\d{4}-\d{2}-\d{2})")
RESENT = re.compile(r"b-\d{4}-\d{2}-\d{2}-(\d{2})\.csv$")
RESIGNED = ("2026-08-01", "2026-09-18")   # finance signed August's MRR again after correcting its workbook
# Finance's code list: (plan_code, finance_code, valid_from, valid_to); an empty valid_to is in force.
PLAN_CODES = [
    ("trial", "SUB-000", "2024-01-01", ""),
    ("internal", "SUB-001", "2024-01-01", ""),
    ("starter", "SUB-100", "2024-01-01", ""),
    ("team", "SUB-210", "2024-01-01", "2026-09-14"),
    ("team", "SUB-215", "2026-09-15", ""),
    ("business", "SUB-220", "2024-01-01", "2026-09-14"),
    ("business", "SUB-210", "2026-09-15", ""),
    ("enterprise", "SUB-900", "2024-01-01", ""),
]


def write_plan_codes(close_root: Path) -> Path:
    path = close_root / "reference" / "plan_codes.csv"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="") as out:
        writer = csv.writer(out, lineterminator="\n")
        writer.writerow(["plan_code", "finance_code", "valid_from", "valid_to"])
        writer.writerows(PLAN_CODES)
    return path


def arrived(path: Path, closed_on: dt.date) -> bool:
    match = DT.search(str(path))
    if not match:
        return True
    day = dt.date.fromisoformat(match.group(1))
    resent = RESENT.search(path.name)
    if resent and int(resent.group(1)) > 1:
        day += dt.timedelta(days=3)
    return day <= closed_on


def cut(drops: Path, target: Path, closed_on: dt.date) -> None:
    for path in drops.rglob("*"):
        if path.is_file() and not path.name.startswith("_") and arrived(path, closed_on):
            out = target / path.relative_to(drops)
            out.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, out)


def write_calendar(close_root: Path, closed: list[tuple[str, str]]) -> None:
    close_root.mkdir(parents=True, exist_ok=True)
    with (close_root / "calendar.csv").open("w", newline="") as out:
        writer = csv.writer(out, lineterminator="\n")
        writer.writerow(["month", "closed_on"])
        writer.writerows(closed)


def build(repo: Path, drops: Path, close_root: Path, work: Path) -> Path:
    warehouse = work / "warehouse.duckdb"
    (work / "profiles.yml").write_text(PROFILE.format(warehouse=warehouse))
    env = {"PATH": "/usr/bin:/bin", "HOME": str(work), "LANG": "C.UTF-8", "DH_DROPS_ROOT": str(drops),
           "DH_CLOSE_ROOT": str(close_root), "DBT_SEND_ANONYMOUS_USAGE_STATS": "false", "DO_NOT_TRACK": "1"}
    done = subprocess.run([sys.executable, "-I", "-B", "-m", "dbt.cli.main", "build", "--project-dir", str(repo),
                           "--profiles-dir", str(work), "--target-path", str(work / "target"),
                           "--log-path", str(work / "logs"), "--no-partial-parse"],
                          cwd=repo, env=env, capture_output=True, text=True, timeout=1800)
    if done.returncode != 0:
        sys.stdout.write(done.stdout[-6000:])
        keep = Path(os.environ.get("DH_CLOSE_DEBUG", ""))
        if keep.name:
            shutil.copytree(work, keep, dirs_exist_ok=True)
        raise SystemExit(f"close: the base build failed over the drops of {drops}")
    return warehouse


def sign_revenue(warehouse: Path, month: str, out: Path) -> int:
    con = duckdb.connect(str(warehouse), read_only=True)
    out.parent.mkdir(parents=True, exist_ok=True)
    con.execute(f"""
        copy (
            select cast(month as date) as month, account_id, cast(sum(net_revenue_usd) as decimal(18, 2)) as net_revenue_usd
            from marts.mart_finance__revenue_monthly
            where month = date '{month}'
            group by all
            order by account_id
        ) to '{out}' (format parquet)""")
    n = con.execute(f"select count(*) from read_parquet('{out}')").fetchone()[0]
    con.close()
    return n


def sign_mrr(drops: Path, repo: Path, month: str, signed_on: str, codes: Path, out: Path) -> int:
    """Finance's workbook: invoice-based MRR per account and plan, the company's own accounts left out,
    each plan named by finance's code in force on the signing day."""
    con = duckdb.connect()
    con.execute("set TimeZone = 'UTC'")
    tb = f"{drops}/tallybird"
    out.parent.mkdir(parents=True, exist_ok=True)
    con.execute(f"""
        create temp table skus as
        select plan_code, finance_code as finance_sku from read_csv('{codes}', all_varchar=true)
        where cast(valid_from as date) <= date '{signed_on}'
          and (coalesce(valid_to, '') = '' or cast(valid_to as date) >= date '{signed_on}')""")
    dup = con.execute("select plan_code from skus group by 1 having count(*) > 1").fetchall()
    assert not dup, f"two codes in force for {dup} on {signed_on}"
    con.execute(f"""
        create temp table fx as
        select cast(month as date) as month, currency, cast(usd_per_unit as decimal(12, 6)) as usd_per_unit
        from read_csv('{repo}/seeds/fx_monthly.csv', all_varchar=true)""")
    con.execute(f"""
        create temp table invoices as
        select invoice_id, customer_ref, currency, status, cast(_revision as int) as revision,
               timezone('UTC', timezone('Europe/Dublin', strptime(issued_at, '%Y-%m-%d %H:%M:%S'))) as issued_at
        from read_csv('{tb}/invoices/*/*.csv', all_varchar=true, hive_partitioning=true, filename=true)
        qualify row_number() over (partition by invoice_id order by cast(_revision as int) desc, dt desc, filename desc) = 1""")
    con.execute(f"""
        create temp table lines as
        select invoice_id, cast(_revision as int) as revision, cast(line_no as int) as line_no, kind, plan_code,
               cast(amount_minor as bigint) as amount_minor
        from read_csv('{tb}/invoice_lines/*/*.csv', all_varchar=true, hive_partitioning=true, filename=true)
        qualify row_number() over (partition by invoice_id, _revision, line_no order by dt desc, filename desc) = 1""")
    snapshot = sorted((drops / "rookbook" / "accounts").glob("dt=*"))[-1] / "accounts.jsonl"
    con.execute(f"""
        create temp table accounts as
        select json->>'account_id' as account_id, json->>'billing_ref' as billing_ref,
               ((json->>'segment') = 'Internal' or (json->>'is_test') = 'Y') as internal
        from read_ndjson_objects('{snapshot}')""")
    con.execute(f"""
        copy (
            select date '{month}' as month, coalesce(a.account_id, 'UNMAPPED') as account_id, skus.finance_sku as plan_code,
                   cast(sum(cast(cast(l.amount_minor as decimal(18, 0)) * fx.usd_per_unit * 0.01 as decimal(18, 2))) as decimal(18, 2)) as mrr_usd,
                   date '{signed_on}' as signed_on
            from invoices i
            join lines l on l.invoice_id = i.invoice_id and l.revision = i.revision and l.kind = 'subscription'
            join fx on fx.month = date '{month}' and fx.currency = i.currency
            join skus on skus.plan_code = l.plan_code
            left join accounts a on a.billing_ref = i.customer_ref and a.billing_ref <> 'N/A'
            where i.status <> 'void' and date_trunc('month', i.issued_at) = date '{month}'
              and not coalesce(a.internal, false)
            group by all
            order by account_id, plan_code
        ) to '{out}' (format parquet)""")
    n = con.execute(f"select count(*) from read_parquet('{out}')").fetchone()[0]
    con.close()
    return n


def codes_on(day: str) -> dict[str, str]:
    """plan_code -> finance's code in force on `day`."""
    return {plan: code for plan, code, start, end in PLAN_CODES if start <= day and (not end or end >= day)}


def resign_mrr(first: Path, out: Path, first_signed_on: str, signed_on: str) -> tuple[int, int]:
    """Finance's second signature of a month: the whole month again, every 9th per-seat row (by account and
    plan) corrected by +8% and the smallest per-seat row withdrawn, every plan named by the code in force on
    the day of this signature. Returns (rows, rows changed or gone)."""
    before, after = codes_on(first_signed_on), codes_on(signed_on)
    recode = {before[plan]: after[plan] for plan in before}
    cases = " ".join(f"when '{a}' then '{b}'" for a, b in sorted(recode.items()))
    con = duckdb.connect()
    con.execute(f"""
        create temp table first as
        select * replace (case plan_code {cases} else plan_code end as plan_code),
               row_number() over (order by account_id, plan_code) as n,
               plan_code in ('{before["team"]}', '{before["business"]}') as per_seat
        from read_parquet('{first}', hive_partitioning=false)""")
    gone = con.execute("select account_id, plan_code from first where per_seat and mrr_usd > 0 "
                       "order by mrr_usd, account_id limit 1").fetchone()
    con.execute(f"""
        copy (
            select month, account_id, plan_code,
                   case when per_seat and n % 9 = 0 then cast(round(mrr_usd * 1.08, 2) as decimal(18, 2)) else mrr_usd end as mrr_usd,
                   date '{signed_on}' as signed_on
            from first
            where not (account_id = '{gone[0]}' and plan_code = '{gone[1]}')
            order by account_id, plan_code
        ) to '{out}' (format parquet)""")
    rows = con.execute(f"select count(*) from read_parquet('{out}', hive_partitioning=false)").fetchone()[0]
    changed = con.execute("select count(*) from first where per_seat and n % 9 = 0").fetchone()[0] + 1
    con.close()
    return rows, changed


def main() -> int:
    repo, drops, close_root = (Path(p) for p in sys.argv[1:4])
    closed: list[tuple[str, str]] = []
    codes = write_plan_codes(close_root)
    for month, closed_on in CLOSES:
        with tempfile.TemporaryDirectory(prefix="dh-close-") as tmp:
            work = Path(tmp)
            cut_drops, cut_close = work / "drops", work / "close"
            cut(drops, cut_drops, dt.date.fromisoformat(closed_on))
            if close_root.exists():
                shutil.copytree(close_root, cut_close)
            write_calendar(cut_close, closed)
            if not list(cut_close.glob("net_revenue/*/signed.parquet")):
                # Nothing signed yet (the first close): an empty file, so the close's source reads no rows.
                empty = cut_close / "net_revenue" / "month=none" / "signed.parquet"
                empty.parent.mkdir(parents=True)
                duckdb.connect().execute(
                    "copy (select cast(null as date) as month, cast(null as varchar) as account_id, "
                    f"cast(null as decimal(18, 2)) as net_revenue_usd where false) to '{empty}' (format parquet)")
            warehouse = build(repo, cut_drops, cut_close, work)
            tag = month[:7]
            n = sign_revenue(warehouse, month, close_root / "net_revenue" / f"month={tag}" / "signed.parquet")
            m = sign_mrr(cut_drops, repo, month, closed_on, codes, close_root / "mrr" / f"month={tag}" / "signed.parquet")
            closed.append((month, closed_on))
            write_calendar(close_root, closed)
            print(f"close {tag} on {closed_on}: {n} revenue rows, {m} MRR rows")
            if month == RESIGNED[0]:
                first = close_root / "mrr" / f"month={tag}" / "signed.parquet"
                rows, changed = resign_mrr(first, first.with_name("signed-2.parquet"), closed_on, RESIGNED[1])
                print(f"  MRR {tag} signed again on {RESIGNED[1]}: {rows} rows, {changed} corrected or withdrawn")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
