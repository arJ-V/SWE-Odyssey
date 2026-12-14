"""P17: ICU is built into the duckdb 1.1.3 wheel; SET TimeZone and TIMESTAMP WITH TIME ZONE work
offline as `nobody`, provided HOME exists (P18). Run by run_all.sh with no network, as uid 65534,
with HOME set to a directory that exists."""

import os

import duckdb

from _common import Checks

c = Checks("P17")
c.check(os.getuid() == 65534, f"running as uid {os.getuid()}")
c.check(os.path.isdir(os.environ.get("HOME", "")), f"HOME {os.environ.get('HOME')} exists")
con = duckdb.connect()
rows = dict((name, (loaded, installed, mode)) for name, loaded, installed, mode in con.execute(
    "SELECT extension_name, loaded, installed, install_mode FROM duckdb_extensions() "
    "WHERE extension_name IN ('icu', 'json', 'parquet')").fetchall())
c.note(f"extensions: {rows}")
c.check(rows.get("icu", (False,))[0], f"icu loaded: {rows.get('icu')}")
con.execute("LOAD icu")
con.execute("SET TimeZone = 'America/Chicago'")
day = con.execute("SELECT (TIMESTAMPTZ '2026-03-02 02:00:00+00')::DATE").fetchone()[0]
c.check(str(day) == "2026-03-01", f"TIMESTAMPTZ under America/Chicago: 02:00Z is the local day {day}")
c.check(con.execute("SELECT current_setting('TimeZone')").fetchone()[0] == "America/Chicago", "SET TimeZone works")
c.done()
