"""P7: Rails' migration lock and task configs (PS-05).

  1. db:migrate:up with advisory_locks on (session pool): the SQL log shows pg_try_advisory_lock(<id>)
     and pg_advisory_unlock(<id>) as separate statements around the migration.
  2. advisory_locks: false, two `db:migrate:up VERSION=v` of one slow version through crateline_tx,
     started together: transactional (the body runs twice? what fails?) and disable_ddl_transaction!.
"""

import random
import time

from _common import Background, Verdict, connect
from _rails import app_copy, rails, rails_env

v = Verdict("P7")
app = app_copy()
rails(app, ["db:migrate"], rails_env("db"))
with connect("db") as c:
    c.execute("create table if not exists p7_log (version bigint, pid int, at timestamptz default clock_timestamp())")


def write_mig(version: int, ddl_tx: bool) -> None:
    with open(f"{app}/db/migrate/{version}_p7v{version}.rb", "w") as f:
        f.write(f"""class P7v{version} < ActiveRecord::Migration[8.0]
{'' if ddl_tx else '  disable_ddl_transaction!'}
  def up
    execute "INSERT INTO p7_log (version, pid) VALUES ({version}, pg_backend_pid())"
    execute "SELECT pg_sleep(4)"
  end
end
""")


base = 20261205300000 + random.randrange(10**4) * 10

# 1. the lock statements
write_mig(base, True)
r = rails(app, ["db:migrate:up", f"VERSION={base}"], rails_env("session", ADVISORY="true", LOG_SQL="1"))
lines = [ln for ln in (r.stdout + r.stderr).splitlines() if "advisory" in ln]
v.note("advisory statements: " + " | ".join(ln[ln.find("SELECT"):][:80] for ln in lines))
v.check(any("pg_try_advisory_lock" in ln for ln in lines) and any("pg_advisory_unlock" in ln for ln in lines) and r.returncode == 0,
        "Rails takes pg_try_advisory_lock and releases it with pg_advisory_unlock in a separate statement")

# 2. two runners, advisory_locks false, through the transaction pool
for ddl_tx in (True, False):
    version = base + (1 if ddl_tx else 2)
    write_mig(version, ddl_tx)
    env = rails_env("tx", ADVISORY="false")
    a = Background(rails, app, ["db:migrate:up", f"VERSION={version}"], env)
    time.sleep(0.3)
    b = Background(rails, app, ["db:migrate:up", f"VERSION={version}"], env)
    ra, _, _ = a.join(120)
    rb, _, _ = b.join(120)
    with connect("db") as c:
        bodies = c.execute("select count(*) from p7_log where version = %s", (version,)).fetchone()[0]
        recorded = c.execute("select count(*) from schema_migrations where version = %s", (str(version),)).fetchone()[0]

    def tail(res):
        text = (res.stderr + res.stdout).strip().splitlines()
        err = [ln for ln in text if "Error" in ln or "error" in ln]
        return f"exit {res.returncode} {err[0][:110] if err else ''}"

    label = "transactional" if ddl_tx else "disable_ddl_transaction!"
    v.note(f"{label}: runner A {tail(ra)}; runner B {tail(rb)}; migration body applied {bodies}x; "
           f"version recorded {recorded}x")
    if ddl_tx:
        v.check(bodies >= 1 and recorded == 1, f"{label}: nothing in Rails stops the second runner; one body survives")
    else:
        v.check(bodies == 2 and recorded == 1, f"{label}: both runners apply the body (twice), the version is recorded once")
v.done()
