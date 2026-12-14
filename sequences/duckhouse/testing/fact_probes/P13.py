"""P13: Parquet timestamps written as UTC-adjusted read as TIMESTAMPTZ; epoch_ms(BIGINT) returns a
naive UTC TIMESTAMP; to_timestamp(x) takes seconds."""
import tempfile

from _common import Checks, duck, one

c = Checks("P13")
con = duck()
con.execute("set TimeZone = 'UTC'")
path = tempfile.mkdtemp() + "/t.parquet"
con.execute(f"copy (select timestamptz '2026-10-12 08:00:00+00' as ts, timestamp '2026-10-12 08:00:00' as naive) "
            f"to '{path}' (format parquet)")
types = con.execute(f"select typeof(ts), typeof(naive) from read_parquet('{path}')").fetchone()
c.check(types == ("TIMESTAMP WITH TIME ZONE", "TIMESTAMP"), f"Parquet round trip: aware -> {types[0]}, naive -> {types[1]}")
got = con.execute("select typeof(epoch_ms(1791792000000::bigint)), epoch_ms(1791792000000::bigint)::varchar").fetchone()
c.check(got == ("TIMESTAMP", "2026-10-12 08:00:00"), f"epoch_ms(BIGINT): {got}")
got = con.execute("select typeof(to_timestamp(1791792000)), timezone('UTC', to_timestamp(1791792000))::varchar").fetchone()
c.check(got == ("TIMESTAMP WITH TIME ZONE", "2026-10-12 08:00:00"), f"to_timestamp(seconds): {got}")
c.done()
