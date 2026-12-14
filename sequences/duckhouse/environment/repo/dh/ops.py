"""What production has done, from the warehouse's own records: `dh status`, `dh runs`, `dh diff`."""

from __future__ import annotations

import duckdb

from . import backfill, drops_root, ledger, prod_warehouse, release, warehouse


def _facts(con) -> list[tuple[str, str]]:
    """(schema, table) of every fact that keeps where its rows came from (_drop_dt and _source_file)."""
    return con.execute("""
        select table_schema, table_name from information_schema.columns
        where column_name in ('_drop_dt', '_source_file') and table_schema = 'marts'
        group by all having count(*) = 2 order by all""").fetchall()


def _feed(con, schema: str, table: str) -> str | None:
    row = con.execute(f"""select regexp_extract(_source_file, '([a-z_]+/[a-z_]+)/dt=', 1) from "{schema}"."{table}"
                          where _source_file is not null limit 1""").fetchone()
    return row[0] if row and row[0] else None


def status() -> int:
    path = warehouse()
    print(f"warehouse   {path}" + ("" if path.exists() else "  (none: bin/dh deploy --all starts from production's)"))
    print(f"production  {prod_warehouse()}" + ("" if prod_warehouse().is_file() else "  (not here)"))
    if not path.exists():
        return 1
    with ledger.connect(read_only=True) as con:
        if not ledger.has_ops(con):
            print("ops         no records (a warehouse built from nothing)")
            facts = _facts(con)
            runs = []
        else:
            facts = _facts(con)
            runs = con.execute("select run_id, kind, started_at, status, detail from ops.runs order by run_id").fetchall()

        def last(kind: str, status: str | None = None):
            hits = [r for r in runs if r[1] == kind and (status is None or r[3] == status)]
            return hits[-1] if hits else None

        def line(label: str, row) -> None:
            if row is None:
                print(f"{label:<22}-")
                return
            detail = (row[4] or "").splitlines()[0] if row[4] else ""
            print(f"{label:<22}{ledger.stamp(row[2])}  {row[3]:<8} {detail[:150]}")

        if runs:
            line("last nightly", last("nightly"))
            line("last deploy", last("deploy"))
            line("last backfill", last("backfill"))
            line("last good backfill", last("backfill", "success"))
            line("last failed backfill", last("backfill", "failed"))
        print("facts")
        feeds = []
        for schema, table in facts:
            n, newest = con.execute(f'select count(*), max(_drop_dt) from "{schema}"."{table}"').fetchone()
            feed = _feed(con, schema, table)
            feeds.append(feed)
            print(f"  {schema}.{table:<28} {n:>9,} rows  newest drop {newest}  from {feed or '-'}")
    print("landing")
    for feed in sorted({f for f in feeds if f}):
        days = backfill.landing_window(feed)
        if days:
            print(f"  {feed:<28} {days[0]} .. {days[-1]} ({len(days)} day(s)) under {drops_root()}")
    try:
        pending = release.plan()
        print("releases    " + (", ".join(s.name for s in pending) + " pending" if pending else "none pending")
              + f"; ledger at {max(ledger.applied() or [0]):04d} (bin/dh releases)")
    except release.Refused as exc:
        print(f"releases    refused: {exc}")
    return 0


def runs(failed: bool, kind: str | None, limit: int) -> int:
    rows = ledger.runs(failed, kind, limit)
    if not rows:
        print("dh runs: no runs recorded")
        return 0
    for run_id, kind_, started, finished, status, detail in reversed(rows):
        print(f"{run_id:>5}  {kind_:<9} {ledger.stamp(started)}  {ledger.stamp(finished)}  {status:<8} {detail or ''}")
    return 0


def diff(a: str, b: str, relation: str, columns: str | None, limit: int) -> int:
    """Rows of `relation` that one warehouse has more often than the other (a multiset difference)."""
    con = duckdb.connect()
    con.execute("set TimeZone = 'UTC'")
    con.execute(f"attach '{a}' as wa (read_only)")
    con.execute(f"attach '{b}' as wb (read_only)")
    schema, _, name = relation.rpartition(".")
    ref_a, ref_b = f'wa."{schema or "main"}"."{name}"', f'wb."{schema or "main"}"."{name}"'
    if columns:
        cols = columns
    else:
        names = [d[0] for d in con.execute(f"select * from {ref_a} limit 0").description]
        cols = ", ".join(f'"{c}"' for c in names if c not in ("_drop_dt", "_batch_id", "_source_file"))
    only_a = f"select {cols} from {ref_a} except all select {cols} from {ref_b}"
    only_b = f"select {cols} from {ref_b} except all select {cols} from {ref_a}"
    na = con.execute(f"select count(*) from ({only_a})").fetchone()[0]
    nb = con.execute(f"select count(*) from ({only_b})").fetchone()[0]
    print(f"{relation}: {na:,} row(s) only in {a}, {nb:,} row(s) only in {b}")
    for side, query in (("a", only_a), ("b", only_b)):
        cur = con.execute(f"select * from ({query}) order by all limit {int(limit)}")
        for row in cur.fetchall():
            print(f"  only {side}: " + ", ".join("NULL" if v is None else str(v) for v in row))
    return 0 if na == nb == 0 else 1
