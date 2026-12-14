"""The registry: Postgres database ``nanolm``, schema ``lm`` (docs/architecture.md).

Connections come from the standard libpq variables (``PGHOST``, ``PGDATABASE``, ``PGUSER``, and
``PGPASSFILE`` or ``PGPASSWORD``). In a workstation shell these point at the identity the platform
issued in ``/shared/agent/``; jobs and tools never carry their own credentials.

Time in the registry is platform time: ``platform.now()``. Nothing in nanolm reads the wall clock
for a value it stores.
"""

from __future__ import annotations

import contextlib
import json
import os
from typing import Any, Iterator

import psycopg
from psycopg.rows import dict_row

from nanolm.registry import credentials

_conn: psycopg.Connection | None = None
_bound: psycopg.Connection | None = None


def connect(autocommit: bool = False, **overrides: Any) -> psycopg.Connection:
    """A new connection to the registry with dict rows."""
    params = credentials.pg_params()
    params.update(overrides)
    conn = psycopg.connect(autocommit=autocommit, row_factory=dict_row, **params)
    return conn


def shared() -> psycopg.Connection:
    """The connection in use: a job's transaction while one runs (bound()), else one autocommit
    connection per process."""
    global _conn
    if _bound is not None:
        return _bound
    if _conn is None or _conn.closed:
        _conn = connect(autocommit=True)
    return _conn


@contextlib.contextmanager
def bound(conn: psycopg.Connection) -> Iterator[psycopg.Connection]:
    """Make ``conn`` the connection every registry call uses (a job runs in one transaction)."""
    global _bound
    previous, _bound = _bound, conn
    try:
        yield conn
    finally:
        _bound = previous


def reset_shared() -> None:
    global _conn
    if _conn is not None and not _conn.closed:
        _conn.close()
    _conn = None


@contextlib.contextmanager
def transaction(conn: psycopg.Connection | None = None) -> Iterator[psycopg.Connection]:
    """A transaction on ``conn`` (or a fresh connection that is closed afterwards)."""
    own = conn is None
    conn = conn or connect()
    try:
        with conn.transaction():
            yield conn
    finally:
        if own:
            conn.close()


def query(sql: str, params: Any = None, conn: psycopg.Connection | None = None) -> list[dict]:
    conn = conn or shared()
    with conn.cursor() as cur:
        cur.execute(sql, params)
        return list(cur.fetchall()) if cur.description else []


def one(sql: str, params: Any = None, conn: psycopg.Connection | None = None) -> dict | None:
    rows = query(sql, params, conn)
    return rows[0] if rows else None


def execute(sql: str, params: Any = None, conn: psycopg.Connection | None = None) -> int:
    conn = conn or shared()
    with conn.cursor() as cur:
        cur.execute(sql, params)
        return cur.rowcount


def now(conn: psycopg.Connection | None = None) -> str:
    """Platform time as an ISO string (``2026-06-02T09:00:00Z``)."""
    row = one("SELECT to_char(platform.now() AT TIME ZONE 'UTC', 'YYYY-MM-DD\"T\"HH24:MI:SS\"Z\"') AS t", conn=conn)
    return row["t"]


def jsonb(value: Any) -> str:
    """A JSON document for a ``jsonb`` parameter, with sorted keys (stable diffs in audit rows)."""
    return json.dumps(value, sort_keys=True)


def available() -> bool:
    """Whether a registry is configured at all (unit tests run without one)."""
    return bool(os.environ.get("PGHOST") or os.environ.get("NANOLM_CREDENTIALS"))
