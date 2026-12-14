"""Runs (ADR 0002, "Runs" and "Serving a run").

Each published batch version gets one run per UTC day: cutoff C at 00:00Z, one row per entity
with at least one qualifying event in the version's window as known at C. Runs are sparse: an
entity absent from a run has no value in it. A run lives in snap.<name>__v<k> (its rows, with
as_of = C) and meta.runs (ref, as_of, computed_at, definition_sha, rows, served_from, served_until).

Run C is served from C + lag until the next run is served, and never at or after C + ttl, by the
version's own lag and ttl (its registry entry). meta.runs records both for each run: served_from is
C + lag, served_until is C + ttl (NULL for a version without a ttl).
"""

from __future__ import annotations

import datetime as dt

from featurely import clock
from featurely.offline import known
from featurely.registry import Version


def cutoffs(until: dt.datetime, retention_days: int) -> list[dt.datetime]:
    """The daily cutoffs of the retention window ending at the last cutoff at or before `until`."""
    last = clock.day_start(until)
    return [last - dt.timedelta(days=i) for i in reversed(range(retention_days))]


def ensure_table(con, version: Version) -> None:
    con.execute(f"CREATE TABLE IF NOT EXISTS {version.table} "
                f"(entity_id VARCHAR NOT NULL, as_of TIMESTAMP NOT NULL, value {version.sql_type})")


def computed(con, ref: str) -> dict[dt.datetime, str]:
    """as_of (naive UTC) -> definition_sha of the runs of `ref` in the store."""
    return dict(con.execute("SELECT as_of, definition_sha FROM meta.runs WHERE ref = ?", [ref]).fetchall())


def compute(con, cfg, version: Version, as_of: dt.datetime) -> int:
    """Compute (or recompute) the run of `version` at cutoff `as_of`; its row count."""
    sql = (cfg.repo / version.sql).read_text(encoding="utf-8").strip().rstrip(";")
    ensure_table(con, version)
    known.recreate(con, as_of)
    cutoff = clock.to_naive_utc(as_of)
    con.execute("BEGIN TRANSACTION")
    try:
        con.execute(f"DELETE FROM {version.table} WHERE as_of = ?", [cutoff])
        con.execute(f"INSERT INTO {version.table} SELECT q.entity_id, $as_of, q.value FROM (\n{sql}\n) AS q",
                    {"as_of": cutoff})
        rows = con.execute(f"SELECT count(*) FROM {version.table} WHERE as_of = ?", [cutoff]).fetchone()[0]
        con.execute("DELETE FROM meta.runs WHERE ref = ? AND as_of = ?", [version.ref, cutoff])
        lag, ttl = version.lag_delta or dt.timedelta(0), version.ttl_delta
        con.execute("INSERT INTO meta.runs VALUES (?, ?, ?, ?, ?, ?, ?)",
                    [version.ref, cutoff, clock.to_naive_utc(clock.now()), cfg.definition_sha(version.ref), rows,
                     cutoff + lag, None if ttl is None else cutoff + ttl])
        con.execute("COMMIT")
    except Exception:
        con.execute("ROLLBACK")
        raise
    return rows


def latest(con, ref: str) -> dt.datetime | None:
    """The cutoff of the latest run of `ref` (naive UTC), or None."""
    return con.execute("SELECT max(as_of) FROM meta.runs WHERE ref = ?", [ref]).fetchone()[0]


def in_force(con, version: Version, at: dt.datetime) -> dt.datetime | None:
    """The cutoff of the run of `version` in force at `at` (naive UTC), or None when none is: its
    latest run served from `at` or earlier, unless that run is no longer served at `at`."""
    moment = clock.to_naive_utc(at)
    row = con.execute("SELECT as_of, served_until FROM meta.runs WHERE ref = ? AND served_from <= ? "
                      "ORDER BY as_of DESC LIMIT 1", [version.ref, moment]).fetchone()
    if row is None or (row[1] is not None and moment >= row[1]):
        return None
    return row[0]
