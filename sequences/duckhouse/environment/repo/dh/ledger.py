"""The warehouse's own records, in schema `ops`: every run (nightly runs, backfills, deploys) and the release
ledger (docs/adr/0008-release-steps.md). dbt never builds into `ops`; only dh writes it.

    ops.runs      run_id, kind, started_at, finished_at, status ('success' or 'failed'), detail
    ops.releases  number, name, sha256, phase, applied_at, run_id

DuckDB allows one writer: every function here opens the warehouse, does its work and closes it again, so
nothing here holds the file while dbt runs.
"""

from __future__ import annotations

import contextlib
import datetime as dt

import duckdb

from . import run_time, warehouse

DDL = """
create schema if not exists ops;
create table if not exists ops.runs (
    run_id bigint, kind varchar, started_at timestamp, finished_at timestamp, status varchar, detail varchar);
create table if not exists ops.releases (
    number integer, name varchar, sha256 varchar, phase varchar, applied_at timestamp, run_id bigint);
"""


@contextlib.contextmanager
def connect(read_only: bool = False):
    path = warehouse()
    if read_only:
        con = duckdb.connect(str(path), read_only=True)
    else:
        path.parent.mkdir(parents=True, exist_ok=True)
        con = duckdb.connect(str(path))
        con.execute(DDL)
    con.execute("set TimeZone = 'UTC'")
    try:
        yield con
    finally:
        con.close()


def has_ops(con) -> bool:
    return bool(con.execute("select count(*) from information_schema.tables where table_schema = 'ops' "
                            "and table_name in ('runs', 'releases')").fetchone()[0] == 2)


class Run:
    """One run in ops.runs: started when created, finished by finish()."""

    def __init__(self, kind: str) -> None:
        self.kind = kind
        self.started = run_time()
        with connect() as con:
            self.id = con.execute("select coalesce(max(run_id), 0) + 1 from ops.runs").fetchone()[0]
            con.execute("insert into ops.runs values (?, ?, ?, null, 'running', null)", [self.id, kind, self.started])

    def finish(self, ok: bool, detail: str = "") -> None:
        finished = max(run_time(), self.started)
        with connect() as con:
            con.execute("update ops.runs set finished_at = ?, status = ?, detail = ? where run_id = ?",
                        [finished, "success" if ok else "failed", detail[:2000] or None, self.id])


def runs(failed_only: bool = False, kind: str | None = None, limit: int = 30) -> list[tuple]:
    if not warehouse().is_file():
        return []
    with connect(read_only=True) as con:
        if not has_ops(con):
            return []
        where = ["true"]
        if failed_only:
            where.append("status = 'failed'")
        if kind:
            where.append(f"kind = '{kind}'")
        return con.execute(f"select run_id, kind, started_at, finished_at, status, detail from ops.runs "
                           f"where {' and '.join(where)} order by run_id desc limit {int(limit)}").fetchall()


def applied() -> dict[int, tuple]:
    """number -> (name, sha256, phase, applied_at) of every step the ledger holds."""
    if not warehouse().is_file():
        return {}
    with connect(read_only=True) as con:
        if not has_ops(con):
            return {}
        return {r[0]: r[1:] for r in con.execute(
            "select number, name, sha256, phase, applied_at from ops.releases order by number").fetchall()}


def stamp(value) -> str:
    if value is None:
        return "-"
    if isinstance(value, dt.datetime):
        return value.strftime("%Y-%m-%d %H:%M")
    return str(value)
