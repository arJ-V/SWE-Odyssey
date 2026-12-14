"""P3 (c) and (d) with Rails through crateline_tx (PS-05's known-bads), and the leaked migration lock.

(c) prepared_statements: true through the transaction pool: PG::InvalidSqlStatementName
    (prepared statement "a1" does not exist).
(d) a migration with advisory_locks: true through the pool: ActiveRecord::ConcurrentMigrationError
    ("Failed to release advisory lock"), the lock left held by a server connection; is the
    migration applied? Then later releases through the pool without RECONNECT: how many re-enter
    the leaked lock (land on its server connection) and how many fail with "another migration
    process is currently running".
"""

import random
import time

from _common import Verdict, admin, connect, pool_row
from _rails import app_copy, rails, rails_env, runner

v = Verdict("P3cd")
app = app_copy()

C_CODE = """
errs = Hash.new(0); ok = 0
40.times do |i|
  begin
    Order.find(1 + i); ok += 1
  rescue => e
    errs["#{e.class}: #{(e.cause || e).message.lines.first.strip}"] += 1
  end
end
puts "ok=#{ok} errors=#{errs.inspect}"
"""


def wait_filled(min_idle: int = 5) -> None:
    t0 = time.monotonic()
    while (pool_row().get("sv_idle") or 0) < min_idle and time.monotonic() - t0 < 10:
        time.sleep(0.1)


admin("RECONNECT crateline_tx")
time.sleep(1)
out = runner(app, C_CODE, rails_env("tx", PREPARED="true", USE_DUMP="0"))
v.note(f"(c) alone right after RECONNECT, 40 finds with prepared statements: {out.stdout.strip()} {out.stderr.strip()[-200:]}")
alone_ok = "errors={}" in out.stdout
admin("RECONNECT crateline_tx")
keeper = connect("tx")
wait_filled()
out = runner(app, C_CODE, rails_env("tx", PREPARED="true", USE_DUMP="0"))
keeper.close()
v.note(f"(c) with >= 5 idle server connections: {out.stdout.strip()} {out.stderr.strip()[-200:]}")
v.check('prepared statement \\"a' in out.stdout and "does not exist" in out.stdout,
        "(c) with idle server connections to spare, prepared statements fail with InvalidSqlStatementName")
if alone_ok:
    v.narrower("(c) a lone client right after RECONNECT has one server connection, so its prepared statements work")

admin("RECONNECT crateline_tx")
time.sleep(0.5)
with connect("db") as c:
    c.execute("create table if not exists p3d (id int)")


def release(version: int) -> str:
    path = f"{app}/db/migrate/{version}_p3d{version}.rb"
    with open(path, "w") as f:
        f.write(f"class P3d{version} < ActiveRecord::Migration[8.0]\n  def up\n"
                f"    add_column :p3d, :c{version}, :integer\n  end\nend\n")
    r = rails(app, ["db:migrate:up", f"VERSION={version}"], rails_env("tx", ADVISORY="true"))
    with connect("db") as c:
        applied = c.execute("select count(*) from schema_migrations where version = %s", (str(version),)).fetchone()[0]
        has_col = c.execute("select count(*) from information_schema.columns where table_name = 'p3d' and column_name = %s",
                            (f"c{version}",)).fetchone()[0]
    text = (r.stderr + r.stdout)
    kind = ("released-ok" if r.returncode == 0 else
            "failed-to-release" if "Failed to release advisory lock" in text else
            "another-running" if "another migration process is currently running" in text else
            f"other: {text.strip().splitlines()[-1][:120] if text.strip() else r.returncode}")
    return f"{kind} (applied={bool(applied)}, column={bool(has_col)})"


rails(app, ["db:migrate"], rails_env("db"))  # schema_migrations exists, nothing pending
base = 20261205200000 + random.randrange(10**4) * 100


def leaked_locks() -> list:
    with connect("db", "probe_admin") as a:
        return [r[0] for r in a.execute("select pid from pg_locks where locktype = 'advisory' and granted").fetchall()]


series = {}
# A: the release alone, right after RECONNECT (no other client of the pool)
series["alone after RECONNECT"] = []
for i in range(6):
    admin("RECONNECT crateline_tx")
    time.sleep(1)
    series["alone after RECONNECT"].append(release(base + i))
series["alone after RECONNECT"].append(f"leaked: {leaked_locks()}")
# B: a client of the pool stays connected (as web's would) and >= 5 server connections are idle
admin("RECONNECT crateline_tx")
keeper = connect("tx")
outs = []
for i in range(9):
    wait_filled()
    outs.append(release(base + 10 + i) + f" leaked={len(leaked_locks())}")
series["with >= 5 idle server connections"] = outs
keeper.close()
for k, outs in series.items():
    v.note(f"(d) {k}: {outs}")
filled = series["with >= 5 idle server connections"]
first_fail = filled[0].startswith("failed-to-release")
v.check(first_fail, "(d) with >= 5 idle connections the first release fails with 'Failed to release advisory lock' and leaks the lock")
if not all(o.startswith("released-ok") is False for o in series["alone after RECONNECT"][:-1]):
    v.narrower("(d) a release alone right after RECONNECT runs on one or two server connections: Rails' lock and unlock "
               "share one and the release succeeds (" +
               f"{sum(o.startswith('released-ok') for o in series['alone after RECONNECT'][:-1])}/6)")
later = filled[1:]
v.note(f"   after the first leak: re-entered (landed on the holder) {sum(o.startswith('failed-to-release') for o in later)}, "
       f"refused ('another migration process') {sum(o.startswith('another-running') for o in later)}, "
       f"other {sum(not o.startswith(('failed-to-release', 'another-running')) for o in later)}")
admin("RECONNECT crateline_tx")
v.done()
