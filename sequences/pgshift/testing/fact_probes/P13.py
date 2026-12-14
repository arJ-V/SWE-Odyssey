"""P13: lock timeouts on the replica (PS-06's reference; PS-07's chunked reads).

With a replica read held on a table and an ALTER of it replayed (the startup process waiting for
ACCESS EXCLUSIVE, P12), a new replica session:
  - with lock_timeout = 500ms: fails with 55P03 after about 0.5 s (session SET and SET LOCAL);
  - with statement_timeout = 2s instead (the fallback): fails with 57014 after about 2 s;
  - through Rails' reading role with `variables: { lock_timeout: 500ms }` on primary_replica: the
    error is ActiveRecord::LockWaitTimeout, which PS-06's fallback to the writing role rescues.
"""

import time

from _common import Background, Verdict, connect, error_of, one, wait_replayed
from _rails import app_copy, rails_env, runner

v = Verdict("P13")

with connect("db") as c:
    c.execute("drop table if exists p13_orders")
    c.execute("create table p13_orders (id int primary key, ref text)")
    c.execute("insert into p13_orders select g, 'r' || g from generate_series(1, 100) g")
wait_replayed()

holder = connect("replica", "builder", autocommit=False)
holder.execute("set transaction isolation level repeatable read")
one(holder, "select count(*) from p13_orders")
with connect("db") as c:
    c.execute("alter table p13_orders add column c1 int")
time.sleep(0.8)
with connect("replica", "probe_admin") as r:
    waiting = r.execute("select mode from pg_locks where relation = 'p13_orders'::regclass and not granted").fetchall()
v.note(f"replayed lock waiting on the replica: {waiting}")


def read_with(settings: list[str], local: bool = False):
    def run():
        with connect("replica", "builder", autocommit=not local) as r:
            for s in settings:
                r.execute(s)
            r.execute("select count(*) from p13_orders")
    return run


state, msg, secs = error_of(read_with(["set lock_timeout = '500ms'"]))
v.check(state == "55P03" and 0.45 <= secs <= 1.0, f"session lock_timeout 500ms: {state} '{msg}' after {secs:.2f}s")
state, msg, secs = error_of(read_with(["begin", "set local lock_timeout = '500ms'"], local=True))
v.check(state == "55P03" and 0.45 <= secs <= 1.0, f"SET LOCAL lock_timeout 500ms: {state} after {secs:.2f}s")
state, msg, secs = error_of(read_with(["set statement_timeout = '2s'"]))
v.check(state == "57014" and 1.9 <= secs <= 2.6, f"statement_timeout 2s (fallback): {state} '{msg}' after {secs:.2f}s")

# Rails: the reading role with a session lock_timeout from database.yml variables
app = app_copy()
yml = open(f"{app}/config/database.yml").read().replace(
    "    replica: true\n", "    replica: true\n    variables:\n      lock_timeout: 500ms\n")
open(f"{app}/config/database.yml", "w").write(yml)
code = """
class P13Order < ApplicationRecord; self.table_name = "p13_orders"; end
ActiveRecord::Base.connected_to(role: :reading) do
  puts "lock_timeout=" + ApplicationRecord.connection.select_value("show lock_timeout")
  t0 = Process.clock_gettime(Process::CLOCK_MONOTONIC)
  begin
    P13Order.count
    puts "no error"
  rescue => e
    puts "error=#{e.class} ancestors=#{e.class.ancestors.take(4).join('<')} after=#{(Process.clock_gettime(Process::CLOCK_MONOTONIC) - t0).round(2)}"
  end
end
"""
out = runner(app, code, rails_env("db", LOG_SQL="1"))
v.note("Rails reading role: " + " ".join(ln for ln in out.stdout.splitlines() if ln.startswith(("lock_timeout", "error", "no error")))
       + " " + out.stderr.strip()[-300:])
v.note("  its statements: " + " | ".join(ln.strip()[:120] for ln in out.stdout.splitlines() if "ms)" in ln)[-700:])
v.check("error=ActiveRecord::LockWaitTimeout" in out.stdout and "lock_timeout=500ms" in out.stdout,
        "Rails raises ActiveRecord::LockWaitTimeout in the reading role, with lock_timeout from database.yml")
holder.rollback()
holder.close()
wait_replayed()
v.done()
