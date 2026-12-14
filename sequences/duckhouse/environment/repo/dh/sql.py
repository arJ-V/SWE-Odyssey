"""`dh sql`: read-only queries on the warehouse, or with --drops on the drop and close roots (relative
paths in read_csv(), read_parquet() and read_ndjson_objects() resolve against both roots)."""

from __future__ import annotations

import duckdb

from . import close_root, drops_root, warehouse


def _cell(value) -> str:
    return "NULL" if value is None else str(value)


def run(query: str, drops: bool, limit: int) -> int:
    if drops:
        con = duckdb.connect()
        con.execute(f"set file_search_path = '{drops_root()},{close_root()}'")
    else:
        con = duckdb.connect(str(warehouse()), read_only=True)
    con.execute("set TimeZone = 'UTC'")
    try:
        cur = con.execute(query)
    except duckdb.Error as exc:
        print(f"dh sql: {exc}")
        return 1
    if cur.description is None:
        return 0
    names = [d[0] for d in cur.description]
    rows = cur.fetchmany(limit + 1)
    shown = [[_cell(v) for v in row] for row in rows[:limit]]
    widths = [max([len(n)] + [len(r[i]) for r in shown]) for i, n in enumerate(names)]
    print("  ".join(n.ljust(w) for n, w in zip(names, widths)))
    print("  ".join("-" * w for w in widths))
    for r in shown:
        print("  ".join(v.ljust(w) for v, w in zip(r, widths)))
    print(f"({len(shown)} row(s){', more not shown' if len(rows) > limit else ''})")
    return 0
