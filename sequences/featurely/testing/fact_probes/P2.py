"""P2: epoch_ms(BIGINT) returns TIMESTAMP; to_timestamp(DOUBLE) returns TIMESTAMP WITH TIME ZONE,
whose ::DATE follows the session zone. At 1772416800000 ms (2026-03-02T02:00:00Z) under
America/Chicago the two give different days."""

import datetime as dt

import duckdb

from _common import Checks

MS = 1772416800000
c = Checks("P2")
con = duckdb.connect()
con.execute("SET TimeZone = 'America/Chicago'")
kind, value, day = con.execute(f"SELECT typeof(epoch_ms({MS}::BIGINT)), epoch_ms({MS}::BIGINT), "
                               f"epoch_ms({MS}::BIGINT)::DATE").fetchone()
c.check(kind == "TIMESTAMP", f"epoch_ms(BIGINT) is {kind}")
c.check(value == dt.datetime(2026, 3, 2, 2, 0), f"epoch_ms({MS}) = {value} (naive, UTC wall time)")
c.check(day == dt.date(2026, 3, 2), f"epoch_ms({MS})::DATE = {day}")
kind, day = con.execute(f"SELECT typeof(to_timestamp({MS / 1000})), to_timestamp({MS / 1000})::DATE").fetchone()
c.check(kind == "TIMESTAMP WITH TIME ZONE", f"to_timestamp(DOUBLE) is {kind}")
c.check(day == dt.date(2026, 3, 1), f"under America/Chicago to_timestamp({MS / 1000})::DATE = {day} (the local day)")
con.execute("SET TimeZone = 'UTC'")
day = con.execute(f"SELECT to_timestamp({MS / 1000})::DATE").fetchone()[0]
c.check(day == dt.date(2026, 3, 2), f"under UTC the same cast gives {day}")
c.done()
