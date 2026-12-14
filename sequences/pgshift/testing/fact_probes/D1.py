"""D1: the month-end exporter holds one REPEATABLE READ transaction over customers, orders and invoices
for the whole export (on the primary, direct). While it runs, a schema change on orders queues behind it
and every later query of orders queues behind the change (PS-01's stall, with the base's lock policy
there is no lock timeout)."""

import subprocess
import time

from _base import app_env, connect, one
from _common import Background, Verdict

v = Verdict("D1")
env = app_env("exporter", CRATELINE_EXPORT_DIR="/tmp/d1-export")
with connect("db") as c:
    month = one(c, "select to_char(max(issued_at), 'YYYY-MM') from invoices")
    customers = one(c, "select count(distinct customer_id) from invoices where to_char(issued_at, 'YYYY-MM') = %s", (month,))
# about 12 s: pace the statements so the probe has time to watch
pace = 12.0 / customers
code = f"Statements::Export.new(month: {month!r}, dir: '/tmp/d1-export', pace: {pace}).call"
proc = subprocess.Popen(["bin/rails", "runner", code], cwd="/app", env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
samples = []
mon = connect("db")
deadline = time.monotonic() + 60
while proc.poll() is None and time.monotonic() < deadline:
    rows = mon.execute("""select a.pid, a.xact_start, a.backend_xmin::text,
                                 array(select c.relname::text from pg_locks l join pg_class c on c.oid = l.relation
                                       where l.pid = a.pid and l.mode = 'AccessShareLock' and c.relname in ('customers', 'orders', 'invoices')
                                       order by 1)
                            from pg_stat_activity a
                           where a.datname = 'crateline' and a.backend_type = 'client backend' and a.pid <> pg_backend_pid()
                             and exists (select 1 from pg_locks l join pg_class c on c.oid = l.relation
                                         where l.pid = a.pid and c.relname = 'invoices')""").fetchall()
    if rows:
        samples.append((time.monotonic(), rows))
    if len(samples) == 10:
        # a schema change on orders while the export runs, under a 3 s lock_timeout, and a read behind it
        alter = Background(lambda: connect("db").execute("set lock_timeout = '3s'; alter table orders add column d1_probe text"))
        time.sleep(0.5)
        read = Background(lambda: one(connect("db"), "select count(*) from orders where id = 1"))
        alter_res = alter.join(10)
        read_res = read.join(10)
    time.sleep(0.25)
out = proc.communicate(timeout=60)[0]
mon.close()
pids = {r[0] for _, rows in samples for r in rows}
xacts = {r[1] for _, rows in samples for r in rows}
xmins = {r[2] for _, rows in samples for r in rows}
tables = {tuple(r[3]) for _, rows in samples for r in rows}
v.note(f"export of {month}: {customers} statements, {len(samples)} samples over {samples[-1][0] - samples[0][0]:.1f} s; "
       f"backends {pids}, transaction starts {len(xacts)}, snapshot xmins {xmins}, locks {tables}")
v.check(proc.returncode == 0, f"the export finished ({out.strip()[-200:]})")
v.check(len(pids) == 1 and len(xacts) == 1, "one backend, one transaction for the whole export")
v.check(len(xmins) == 1 and None not in xmins, "one snapshot (backend_xmin unchanged): REPEATABLE READ")
v.check(("customers", "invoices", "orders") in tables, "ACCESS SHARE on customers, orders and invoices held together")
_, alter_exc, alter_sec = alter_res
_, read_exc, read_sec = read_res
v.note(f"ALTER TABLE orders under lock_timeout 3s during the export: {type(alter_exc).__name__ if alter_exc else 'applied'} after {alter_sec:.1f}s; "
       f"a read of orders behind it took {read_sec:.1f}s")
v.check(alter_exc is not None and getattr(alter_exc, "sqlstate", None) == "55P03" and alter_sec >= 2.9,
        "the schema change waits behind the export's lock until its timeout")
v.check(read_sec >= 2.0, "a read of orders queued behind the waiting change")
v.done()
