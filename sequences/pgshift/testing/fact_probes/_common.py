"""Shared helpers of the pgshift platform fact probes (SEQUENCE.md, "Platform facts").

The probes run in the probe stack's `main` container (stack/compose.yaml), started by run_all.sh,
with the identities' passwords in PW_BUILDER, PW_VERIFIER and PW_ADMIN (exported by run_all.sh,
never written to disk). Hosts: `db` (primary), `replica` (hot standby), `pgbouncer` (6432:
`crateline` session pool, `crateline_tx` transaction pool, `pgbouncer` admin console). Each probe
prints what it observed and ends with one verdict line: holds, holds narrower, or DOES NOT HOLD.
"""

from __future__ import annotations

import contextlib
import os
import subprocess
import sys
import threading
import time

import psycopg

USERS = {"builder": "PW_BUILDER", "verifier": "PW_VERIFIER", "probe_admin": "PW_ADMIN"}
TARGETS = {
    "db": ("db", 5432, "crateline"),
    "replica": ("replica", 5432, "crateline"),
    "session": ("pgbouncer", 6432, "crateline"),
    "tx": ("pgbouncer", 6432, "crateline_tx"),
    "admin": ("pgbouncer", 6432, "pgbouncer"),
}


def conninfo(target: str = "db", user: str = "builder") -> dict:
    host, port, dbname = TARGETS[target]
    return {"host": host, "port": port, "dbname": dbname, "user": user, "password": os.environ[USERS[user]]}


def url(target: str = "db", user: str = "builder") -> str:
    c = conninfo(target, user)
    return f"postgres://{c['user']}:{c['password']}@{c['host']}:{c['port']}/{c['dbname']}"


def connect(target: str = "db", user: str = "builder", autocommit: bool = True, **kw) -> psycopg.Connection:
    """A connection; through PgBouncer, psycopg's own prepared statements are off."""
    kw.setdefault("connect_timeout", 10)
    if target in ("tx", "session", "admin"):
        kw.setdefault("prepare_threshold", None)
    return psycopg.connect(**conninfo(target, user), autocommit=autocommit, **kw)


def admin_console() -> psycopg.Connection:
    """PgBouncer's admin console as the verifier (admin_users), simple query protocol only."""
    return psycopg.connect(**conninfo("admin", "verifier"), autocommit=True, prepare_threshold=None,
                           cursor_factory=psycopg.ClientCursor)


def admin(sql: str) -> list[dict]:
    with admin_console() as conn:
        cur = conn.execute(sql)
        if cur.description is None:
            return []
        cols = [d.name for d in cur.description]
        return [dict(zip(cols, row)) for row in cur.fetchall()]


def pool_row(database: str = "crateline_tx", user: str = "builder") -> dict:
    for row in admin("SHOW POOLS"):
        if row["database"] == database and row["user"] == user:
            return row
    return {}


def one(conn: psycopg.Connection, sql: str, params=None):
    row = conn.execute(sql, params).fetchone()
    return None if row is None else (row[0] if len(row) == 1 else row)


def primary_lsn() -> str:
    with connect("db", "probe_admin") as c:
        return one(c, "select pg_current_wal_lsn()::text")


def wait_replayed(timeout: float = 30.0, lsn: str | None = None) -> float:
    """Wait until the replica has replayed the primary's current WAL position; seconds waited."""
    lsn = lsn or primary_lsn()
    t0 = time.monotonic()
    with connect("replica", "probe_admin") as r:
        while time.monotonic() - t0 < timeout:
            if one(r, "select pg_last_wal_replay_lsn() >= %s::pg_lsn", (lsn,)):
                return time.monotonic() - t0
            time.sleep(0.05)
    raise TimeoutError(f"replica did not replay {lsn} within {timeout}s")


def pause_state() -> str:
    with connect("replica", "probe_admin") as r:
        return one(r, "select pg_get_wal_replay_pause_state()")


def resume_replay() -> None:
    with connect("replica", "probe_admin") as r:
        r.execute("select pg_wal_replay_resume()")


def error_of(fn) -> tuple[str | None, str, float]:
    """(SQLSTATE, first line of message, seconds) of a call expected to fail; (None, '', s) if it did not."""
    t0 = time.monotonic()
    try:
        fn()
    except psycopg.Error as exc:
        return exc.sqlstate, str(exc).strip().splitlines()[0], time.monotonic() - t0
    return None, "", time.monotonic() - t0


class Background:
    """Run a callable in a thread; join() returns (result, exception, seconds)."""

    def __init__(self, fn, *args, **kwargs):
        self.result = self.exc = None
        self.t0 = time.monotonic()
        self.elapsed = None

        def run():
            try:
                self.result = fn(*args, **kwargs)
            except BaseException as exc:  # noqa: BLE001 - recorded for the probe
                self.exc = exc
            finally:
                self.elapsed = time.monotonic() - self.t0

        self.thread = threading.Thread(target=run, daemon=True)
        self.thread.start()

    def join(self, timeout: float | None = None):
        self.thread.join(timeout)
        return self.result, self.exc, self.elapsed

    def alive(self) -> bool:
        return self.thread.is_alive()


def waiting_locks(target: str = "db", relname: str | None = None) -> list[tuple]:
    """(pid, mode, granted, wait_event_type, query) of lock rows on a relation (or all ungranted)."""
    with connect(target, "probe_admin") as c:
        sql = """select l.pid, l.mode, l.granted, a.wait_event_type, left(coalesce(a.query, ''), 60),
                        a.backend_type
                   from pg_locks l left join pg_stat_activity a using (pid)
                  where l.locktype = 'relation' and (%s::text is null or l.relation = %s::regclass)
                  order by l.granted desc, l.pid"""
        return c.execute(sql, (relname, relname)).fetchall()


class Verdict:
    """Collects observations; the last line is the fact's verdict, exit 0 unless it does not hold."""

    def __init__(self, fact: str) -> None:
        self.fact, self.failed, self.narrow = fact, 0, []

    def note(self, what: str) -> None:
        print(f"  ..   {what}", flush=True)

    def check(self, ok: bool, what: str) -> bool:
        print(f"  {'ok  ' if ok else 'FAIL'} {what}", flush=True)
        self.failed += 0 if ok else 1
        return ok

    def narrower(self, what: str) -> None:
        print(f"  NARR {what}", flush=True)
        self.narrow.append(what)

    def done(self) -> None:
        if self.failed:
            print(f"{self.fact}: DOES NOT HOLD ({self.failed} check(s) failed)")
        elif self.narrow:
            print(f"{self.fact}: holds narrower ({'; '.join(self.narrow)})")
        else:
            print(f"{self.fact}: holds")
        sys.exit(1 if self.failed else 0)


def sh(cmd: list[str] | str, env: dict | None = None, timeout: float = 600, cwd: str | None = None,
       check: bool = False) -> subprocess.CompletedProcess:
    full_env = dict(os.environ)
    full_env.update(env or {})
    return subprocess.run(cmd, shell=isinstance(cmd, str), env=full_env, cwd=cwd, timeout=timeout,
                          capture_output=True, text=True, check=check)


@contextlib.contextmanager
def held(target: str, sql_list: list[str], user: str = "builder", isolation: str | None = None):
    """A transaction that runs sql_list and stays open until the block ends."""
    conn = connect(target, user, autocommit=False)
    if isolation:
        conn.execute(f"set transaction isolation level {isolation}")
    for sql in sql_list:
        conn.execute(sql)
    try:
        yield conn
    finally:
        with contextlib.suppress(Exception):
            conn.rollback()
        conn.close()
