"""P1: a DuckDB connection's TimeZone defaults to the process's zone (TZ=America/Chicago gives
America/Chicago); the house connection (featurely.offline.db.connect(), once the repository exists)
sets UTC. ICU reads TZ once per process, so each zone is probed in a process of its own."""

import os
import subprocess
import sys
import tempfile

from _common import Checks

PROBE = """
import duckdb, sys
con = duckdb.connect()
print(con.execute("SELECT current_setting('TimeZone')").fetchone()[0])
con.execute("SET TimeZone = 'UTC'")
print(con.execute("SELECT current_setting('TimeZone')").fetchone()[0])
"""
HOUSE = """
import os, sys
sys.path.insert(0, sys.argv[1])
from featurely.offline import db
con = db.connect(database=":memory:")
print(con.execute("SELECT current_setting('TimeZone')").fetchone()[0])
print(con.execute("SELECT current_setting('home_directory')").fetchone()[0])
"""

c = Checks("P1")
for zone in ("America/Chicago", "Asia/Kolkata"):
    out = subprocess.run([sys.executable, "-c", PROBE], env={**os.environ, "TZ": zone}, capture_output=True,
                         text=True, check=True).stdout.split()
    c.check(out[0] == zone, f"TZ={zone}: a new connection's TimeZone is {out[0]}")
    c.check(out[1] == "UTC", f"TZ={zone}: SET TimeZone = 'UTC' takes ({out[1]})")

repo = os.environ.get("FEATURELY_REPO", "/app")
if os.path.isfile(os.path.join(repo, "featurely", "offline", "db.py")):
    home = tempfile.mkdtemp(prefix="p1-home-")
    done = subprocess.run([sys.executable, "-c", HOUSE, repo], capture_output=True, text=True,
                          env={**os.environ, "TZ": "America/Chicago", "FEATURELY_HOME": home})
    out = done.stdout.split()
    c.check(done.returncode == 0 and out[:1] == ["UTC"],
            f"featurely.offline.db.connect() under TZ=America/Chicago: TimeZone {out[:1] or done.stderr[-300:]}, "
            f"home_directory {out[1:2]}")
else:
    c.note(f"no featurely/offline/db.py under {repo}: the house connection is checked once the repository exists")
c.done()
