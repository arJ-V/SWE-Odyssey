"""Shared helpers of the relaybox platform fact probes (P1-P8; SEQUENCE.md, "Platform facts").

The probes run in the environment's main container with the grader's identity exported
(`devstack.py sh --verifier`, see run_all.sh): Postgres as `verifier` (PG* variables; it may
create scratch databases) and NATS as `verifier` (NATS_*). The agent's own identity, `builder`,
is read from /shared/agent/credentials.env. Each probe prints what it observed and exits 0 when
the fact holds, 1 when it does not.
"""

from __future__ import annotations

import contextlib
import os
import sys
import uuid

import psycopg


def identity(name: str) -> dict:
    """The connection settings of an identity: verifier (the environment) or builder."""
    if name == "verifier":
        return {k: os.environ[k] for k in ("PGHOST", "PGPORT", "PGUSER", "PGPASSWORD", "PGDATABASE",
                                           "NATS_URL", "NATS_USER", "NATS_PASSWORD")}
    values = {}
    with open("/shared/agent/credentials.env", encoding="utf-8") as handle:
        for line in handle:
            if "=" in line:
                key, value = line.strip().split("=", 1)
                values[key] = value
    return values


def connect(name: str = "verifier", dbname: str | None = None, **kwargs) -> psycopg.Connection:
    i = identity(name)
    return psycopg.connect(host=i["PGHOST"], port=i["PGPORT"], user=i["PGUSER"], password=i["PGPASSWORD"],
                           dbname=dbname or i["PGDATABASE"], **kwargs)


@contextlib.contextmanager
def scratch_database(prefix: str):
    """A new database owned by the verifier, dropped afterwards."""
    name = f"{prefix}_{uuid.uuid4().hex[:8]}"
    with connect(autocommit=True) as admin:
        admin.execute(f"CREATE DATABASE {name}")
    try:
        yield name
    finally:
        with connect(autocommit=True) as admin:
            admin.execute(f"DROP DATABASE IF EXISTS {name} WITH (FORCE)")


class Checks:
    """Collects observations; exit status 0 when every check held."""

    def __init__(self, fact: str) -> None:
        self.fact, self.failed = fact, 0

    def check(self, ok: bool, what: str) -> None:
        print(f"  {'ok  ' if ok else 'FAIL'} {what}")
        self.failed += 0 if ok else 1

    def done(self) -> None:
        print(f"{self.fact}: {'holds' if not self.failed else f'DOES NOT HOLD ({self.failed} check(s) failed)'}")
        sys.exit(1 if self.failed else 0)


def error_of(conn: psycopg.Connection, sql: str, params=None) -> tuple[str | None, str]:
    """(SQLSTATE, message) of a statement expected to fail; (None, '') when it succeeded."""
    try:
        conn.execute(sql, params)
    except psycopg.Error as exc:
        conn.rollback()
        return exc.sqlstate, str(exc).strip().splitlines()[0]
    conn.rollback()
    return None, ""
