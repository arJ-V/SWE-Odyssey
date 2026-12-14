"""P17: a DuckDB file has one writer; a second read-write open, from another process, fails with a
lock error (dh sql opens the warehouse read-only)."""
import subprocess
import sys
import tempfile
import time

from _common import Checks

c = Checks("P17")
path = tempfile.mkdtemp() + "/w.duckdb"
holder = subprocess.Popen([sys.executable, "-c", f"import duckdb, time; con = duckdb.connect('{path}'); "
                           "con.execute('create table t as select 1 x'); print('held', flush=True); time.sleep(30)"],
                          stdout=subprocess.PIPE, text=True)
holder.stdout.readline()
for mode in ("read_only=False", "read_only=True"):
    out = subprocess.run([sys.executable, "-c", f"import duckdb; duckdb.connect('{path}', {mode})"],
                         capture_output=True, text=True)
    c.check(out.returncode != 0 and "lock" in out.stderr.lower(),
            f"second process, {mode}: {(out.stderr.strip().splitlines() or ['opened'])[-1][:200]}")
holder.kill()
holder.wait()
time.sleep(0.2)
out = subprocess.run([sys.executable, "-c", f"import duckdb; print(duckdb.connect('{path}', read_only=True).execute('select x from t').fetchall())"],
                     capture_output=True, text=True)
c.check(out.returncode == 0 and "[(1,)]" in out.stdout, f"after the holder exits: {out.stdout.strip() or out.stderr[-200:]}")
c.done()
