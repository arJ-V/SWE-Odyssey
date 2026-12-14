"""P3: TIMESTAMPTZ to DATE and date_trunc use the session TimeZone, which defaults to the operating
system's (TZ); the profile sets UTC (checked through dbt-duckdb in P25's project as well)."""
import os
import subprocess
import sys

from _common import Checks, DbtProject

c = Checks("P3")
CHILD = ("import duckdb; con = duckdb.connect(); "
         "print(*con.execute(\"select current_setting('TimeZone'), "
         "cast(timestamptz '2026-10-01 03:00:00+00' as date)::varchar, "
         "date_trunc('month', timestamptz '2026-10-01 03:00:00+00')::date::varchar\").fetchone())")
for zone, want in (("America/Chicago", "America/Chicago 2026-09-30 2026-09-01"), ("UTC", "UTC 2026-10-01 2026-10-01")):
    out = subprocess.run([sys.executable, "-c", CHILD], env={**os.environ, "TZ": zone}, capture_output=True, text=True)
    c.check(out.stdout.strip() == want,
            f"TZ={zone}: session zone, DATE and date_trunc of 2026-10-01 03:00Z: {out.stdout.strip() or out.stderr[-300:]}")

p = DbtProject({"models/zone.sql": "select current_setting('TimeZone') as zone, "
                                   "cast(timestamptz '2026-10-01 03:00:00+00' as date) as day"})
done = p.dbt("run", env={"TZ": "America/Chicago"})
rows = p.query("select zone, day::varchar from zone") if done.returncode == 0 else done.stdout[-500:]
c.check(rows in ([("UTC", "2026-10-01")], [("Etc/UTC", "2026-10-01")]), f"dbt-duckdb with profile settings TimeZone: UTC under TZ=America/Chicago: {rows}")
p.cleanup()
c.done()
