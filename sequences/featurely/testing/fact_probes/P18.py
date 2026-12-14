"""P18: DuckDB fails ("Can't find the home directory ... SET home_directory") when HOME does not exist,
and compose graders run code as `nobody` with a HOME they did not make. Run by run_all.sh as uid
65534 with HOME=/nonexistent (nobody's home in /etc/passwd, which does not exist).

What exactly fails, on this image (duckdb 1.1.3, ICU, JSON and Parquet statically linked): every
operation that resolves the extension directory under HOME (duckdb_extensions(), INSTALL); plain
queries, LOAD of a built-in extension, SET TimeZone, TIMESTAMP WITH TIME ZONE and Parquet do not.
`SET home_directory` to an existing directory first makes everything work."""

import os
import tempfile

import duckdb

from _common import Checks, error_of

c = Checks("P18")
home = os.environ.get("HOME", "")
c.check(os.getuid() == 65534 and not os.path.exists(home), f"uid {os.getuid()}, HOME={home} (does not exist)")

failing = {
    "SELECT * FROM duckdb_extensions()": "SELECT extension_name, loaded FROM duckdb_extensions()",
    "INSTALL icu": "INSTALL icu",
}
working = {
    "a plain query": "SELECT 1",
    "LOAD icu": "LOAD icu",
    "SET TimeZone": "SET TimeZone = 'America/Chicago'",
    "TIMESTAMPTZ::DATE": "SELECT (TIMESTAMPTZ '2026-03-02 02:00:00+00')::DATE",
    "COPY TO parquet": f"COPY (SELECT 1 AS x) TO '{tempfile.mkdtemp(prefix='p18-')}/x.parquet' (FORMAT parquet)",
}
for what, sql in failing.items():
    error = error_of(lambda: duckdb.connect().execute(sql).fetchall())
    c.check("Can't find the home directory" in error and "home_directory" in error, f"{what}: {error.splitlines()[0][:150]}")
for what, sql in working.items():
    error = error_of(lambda: duckdb.connect().execute(sql).fetchall())
    c.check(not error, f"{what}: {error[:150] or 'works'}")

fresh = duckdb.connect()
directory = tempfile.mkdtemp(prefix="p18-duckdb-home-")
fresh.execute(f"SET home_directory = '{directory}'")
error = error_of(lambda: fresh.execute("SELECT count(*) FROM duckdb_extensions()").fetchall())
c.check(not error, f"after SET home_directory = <existing dir>: duckdb_extensions() {error[:120] or 'works'}")
c.done()
