"""P6: one process at a time may open a DuckDB file read-write; while it holds the file, another
process can open it neither read-write nor read-only. (Why the streaming consumer never opens the
offline store, ADR 0007.)"""

import os
import subprocess
import sys
import tempfile
import time

import duckdb

from _common import Checks

c = Checks("P6")
path = os.path.join(tempfile.mkdtemp(prefix="p6-"), "store.duckdb")
duckdb.connect(path).execute("CREATE TABLE t AS SELECT 1 AS x").close()
holder = subprocess.Popen([sys.executable, "-c", "import duckdb, sys, time; con = duckdb.connect(sys.argv[1]); "
                           "print('open', flush=True); time.sleep(30)", path], stdout=subprocess.PIPE, text=True)
assert holder.stdout.readline().strip() == "open"
try:
    for mode in ("read-write", "read-only"):
        probe = subprocess.run([sys.executable, "-c", "import duckdb, sys; duckdb.connect(sys.argv[1], read_only="
                                f"{mode == 'read-only'}).execute('SELECT * FROM t').fetchall()", path],
                               capture_output=True, text=True, timeout=60)
        message = (probe.stderr.strip().splitlines() or [""])[-1]
        c.check(probe.returncode != 0 and "lock" in message.lower(),
                f"a second process opening it {mode} while another holds it: {message[:160]}")
finally:
    holder.kill()
    holder.wait()
time.sleep(0.2)
c.check(duckdb.connect(path).execute("SELECT x FROM t").fetchone() == (1,), "after the holder exits it opens")
c.done()
