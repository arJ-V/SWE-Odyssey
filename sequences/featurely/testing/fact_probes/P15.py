"""P15: fetching a TIMESTAMP WITH TIME ZONE into Python needs pytz, and returns an aware datetime in
the session zone; without pytz the fetch fails."""

import datetime as dt
import subprocess
import sys

import duckdb

from _common import Checks

c = Checks("P15")
without = subprocess.run([sys.executable, "-c", "import sys; sys.modules['pytz'] = None\nimport duckdb\n"
                          "con = duckdb.connect(); con.execute(\"SET TimeZone = 'America/Chicago'\")\n"
                          "print(con.execute(\"SELECT TIMESTAMPTZ '2026-03-02 12:00:00+00'\").fetchone())"],
                         capture_output=True, text=True)
message = (without.stderr.strip().splitlines() or [""])[-1]
c.check(without.returncode != 0 and "pytz" in message, f"without pytz: {message[:140]}")
import pytz  # noqa: E402,F401

con = duckdb.connect()
con.execute("SET TimeZone = 'America/Chicago'")
value = con.execute("SELECT TIMESTAMPTZ '2026-03-02 12:00:00+00'").fetchone()[0]
c.check(value.tzinfo is not None and value.utcoffset() == dt.timedelta(hours=-6) and value.hour == 6,
        f"with pytz {pytz.__version__}: {value.isoformat()} ({value.tzinfo})")
c.check(value == dt.datetime(2026, 3, 2, 12, tzinfo=dt.timezone.utc), "the same instant as 12:00Z")
c.done()
