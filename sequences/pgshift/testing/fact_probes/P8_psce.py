"""P8 (second half): a column added while transactions run prepared SELECTs of the table
(SEQUENCE.md P8; DESIGN_REVIEW "enumerate_columns_in_select_statements").

Rails with prepared_statements on (a direct connection; the session pool behaves the same), in a
transaction, runs Order.find (a cached prepared statement); the column is added on the primary; the
next transaction's Order.find:
  - SELECT * (enumerate off): ActiveRecord::PreparedStatementCacheExpired ("cached plan must not
    change result type"), on db and on the replica (reading role) once the ALTER is replayed;
  - enumerate on: no error.
Outside a transaction Rails deallocates and retries, so only transactions fail. (Rails' query cache is
off for the probe: a cached result would hide the statement.)
"""

import random

from _common import Verdict, url
from _rails import app_copy, rails_env, runner

v = Verdict("P8_psce")
app = app_copy()

CODE = """
admin = PG.connect(ENV["ADMIN_URL"])
def wait_replayed(admin)
  lsn = admin.exec("select pg_current_wal_lsn()").getvalue(0, 0)
  r = PG.connect(ENV["REPLICA_ADMIN_URL"])
  200.times { break if r.exec_params("select pg_last_wal_replay_lsn() >= $1::pg_lsn", [lsn]).getvalue(0, 0) == "t"; sleep 0.05 }
  r.close
end
ids = (1..50).to_a
%w[writing reading].each do |role|
  ActiveRecord::Base.connected_to(role: role.to_sym) do
  ActiveRecord::Base.uncached do
    Order.transaction { Order.find(ids.shift) }
    Order.transaction { Order.find(ids.shift) }
    col = "psce_#{role}_#{rand(10**6)}"
    admin.exec("ALTER TABLE orders ADD COLUMN #{col} int")
    wait_replayed(admin)
    begin
      Order.transaction { Order.find(ids.shift) }
      puts "#{role}: in-transaction find ok"
    rescue => e
      puts "#{role}: in-transaction #{e.class}: #{e.message.lines.first.strip}"
    end
    begin
      Order.find(ids.shift)
      puts "#{role}: plain find ok"
    rescue => e
      puts "#{role}: plain #{e.class}"
    end
  end
  end
end
"""

for enumerate_ in ("0", "1"):
    env = rails_env("db", PREPARED="true", ENUMERATE=enumerate_, USE_DUMP="0",
                    ADMIN_URL=url("db", "probe_admin"), REPLICA_ADMIN_URL=url("replica", "probe_admin"))
    out = runner(app, CODE, env)
    lines = out.stdout.strip().splitlines()
    v.note(f"enumerate_columns_in_select_statements={'true' if enumerate_ == '1' else 'false'}: {lines} {out.stderr.strip()[-200:]}")
    if enumerate_ == "0":
        v.check(sum("PreparedStatementCacheExpired" in ln for ln in lines) == 2,
                "SELECT *: a transaction after the column add fails with PreparedStatementCacheExpired, on db and on the replica")
        v.check(sum("plain find ok" in ln for ln in lines) == 2, "outside a transaction Rails retries")
    else:
        v.check(sum("in-transaction find ok" in ln for ln in lines) == 2,
                "enumerated columns: no error on db or on the replica")
v.done()
