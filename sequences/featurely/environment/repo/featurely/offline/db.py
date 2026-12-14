"""The house DuckDB connection (ADR 0002). Every connection to the offline store, and every scratch
DuckDB the store uses, is opened here:

- the session zone is UTC: a new DuckDB connection takes the process's zone (TZ, which is
  America/Chicago on the batch hosts), and TIMESTAMP WITH TIME ZONE values then follow it;
- DuckDB's home directory is $FEATURELY_HOME/duckdb, set before anything else runs: DuckDB looks
  for its extension directory under $HOME, which the jobs' accounts do not always have.

One process at a time may hold the offline store read-write; the streaming consumer never opens it
(ADR 0007).
"""

from __future__ import annotations

from pathlib import Path

import duckdb

from featurely import config as config_module

STAGING_SQL = Path(__file__).resolve().with_name("staging.sql")


def connect(cfg=None, *, read_only: bool = False, database: str | None = None) -> duckdb.DuckDBPyConnection:
    """The offline store (or `database`, e.g. ":memory:"), UTC, with the store's DuckDB home."""
    cfg = cfg or config_module.load()
    target = database or str(cfg.offline_path)
    cfg.duckdb_home.mkdir(parents=True, exist_ok=True)
    if target != ":memory:":
        Path(target).parent.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(target, read_only=read_only)
    con.execute(f"SET home_directory = '{cfg.duckdb_home}'")
    con.execute("SET TimeZone = 'UTC'")
    return con


def ensure_schema(con: duckdb.DuckDBPyConnection) -> None:
    """The raw tables, meta.runs and the staging views (staging.sql), created if missing."""
    con.execute(STAGING_SQL.read_text(encoding="utf-8"))


def table_exists(con: duckdb.DuckDBPyConnection, qualified: str) -> bool:
    schema, name = qualified.split(".", 1)
    return bool(con.execute("SELECT count(*) FROM information_schema.tables WHERE table_schema = ? AND table_name = ?",
                            [schema, name]).fetchone()[0])
