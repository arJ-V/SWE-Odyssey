"""B4 (the part measurable without the base) and PS-01's ceiling.

Under a 20-client load on the probe app (4 Puma x 8 threads on the session pool `crateline`, as at
the base):
  1. Rails boots as `nobody` from a tree copy with the image's gems and a bootsnap cache in the
     run's HOME: `bin/rails runner` cold (empty cache), then warm; and the same app eager-loaded.
     (The base has ~136 files; the probe app is small, so this is a lower bound.)
  2. PS-01's reference policy as a migration (lock_timeout 2s, five attempts, waits 1, 2, 4, 8 s),
     released with `bin/rails db:migrate:up` through `crateline` while the grader holds a
     REPEATABLE READ transaction that has read `orders` for 45 s: from the first lock wait to the
     runner's exit (ticket ceiling 35 s), the waits' starts, the longest lock wait of any backend
     (ceiling 3 s), and the load's slowest request (ceiling 10 s).
  3. Memory: RSS of a booted Puma process.
"""

import os
import random
import shutil
import threading
import time

from _common import Background, Verdict, connect, one
from _rails import Load, Puma, app_copy, rails, rails_env

v = Verdict("B4")
app = app_copy()
puma = Puma(app, rails_env("session", ACTOR_MODE="session"), n=4, threads=8)
load = Load(puma.ports, clients=20)
time.sleep(3)

# 1. boot as nobody
tree, home = "/tmp/b4_tree", "/tmp/b4_home"
shutil.rmtree(tree, ignore_errors=True)
shutil.rmtree(home, ignore_errors=True)
shutil.copytree(app, tree)
os.makedirs(home)
os.system(f"chown -R 65534:65534 {tree} {home}")
env_line = " ".join(f"{k}='{val}'" for k, val in rails_env("session").items())
times = {}
for label, extra in [("cold cache", "BOOTSNAP=1"), ("warm cache", "BOOTSNAP=1"), ("warm cache, eager_load", "BOOTSNAP=1 EAGER=1"),
                     ("no bootsnap", "BOOTSNAP=0")]:
    cmd = (f"cd {tree} && setpriv --reuid=65534 --regid=65534 --clear-groups env HOME={home} "
           f"BOOTSNAP_CACHE_DIR={home}/.cache/bootsnap {env_line} {extra} bundle exec bin/rails runner 'print Order.count'")
    t0 = time.monotonic()
    rc = os.system(cmd + " >/dev/null 2>&1")
    times[label] = (round(time.monotonic() - t0, 2), rc)
v.note(f"`bin/rails runner` as nobody under the 20-client load (seconds, exit): {times}")
v.check(all(t < 20 and rc == 0 for t, rc in times.values()), "every boot under 20 s")

# 2. PS-01's policy and ceilings
ver = 20261205400000 + random.randrange(10**4)
col = f"b4c{ver}"
rails(app, ["db:migrate"], rails_env("db"))  # schema_migrations exists; nothing pending

episodes, longest, stop = [], {"wait": 0.0}, threading.Event()


def monitor():
    open_waits: dict = {}
    with connect("db", "probe_admin") as a:
        while not stop.is_set():
            now = time.monotonic()
            rows = a.execute("""select l.pid, left(s.query, 30) from pg_locks l join pg_stat_activity s using (pid)
                                 where not l.granted and l.locktype = 'relation'""").fetchall()
            current = {pid: q for pid, q in rows}
            for pid, q in current.items():
                open_waits.setdefault(pid, (now, q))
            for pid in list(open_waits):
                if pid not in current:
                    t_start, q = open_waits.pop(pid)
                    longest["wait"] = max(longest["wait"], now - t_start)
                    if q.lower().startswith("alter table orders add"):
                        episodes.append((t_start, now))
            time.sleep(0.1)


with open(f"{app}/db/migrate/{ver}_b4_policy.rb", "w") as f:
    f.write(f"""class B4Policy < ActiveRecord::Migration[8.0]
  disable_ddl_transaction!
  def up
    waits = [1, 2, 4, 8]
    attempt = 0
    begin
      attempt += 1
      transaction do
        execute "SET LOCAL lock_timeout = '2s'"
        execute "ALTER TABLE orders ADD COLUMN {col} int"
      end
    rescue ActiveRecord::LockWaitTimeout
      raise if attempt >= 5
      sleep waits[attempt - 1]
      retry
    end
  end
end
""")
load.stop()
load = Load(puma.ports, clients=20)
hold = connect("db", autocommit=False)
hold.execute("set transaction isolation level repeatable read")
one(hold, "select count(*) from orders")
mon = threading.Thread(target=monitor, daemon=True)
mon.start()
t_start = time.monotonic()
run = Background(rails, app, ["db:migrate:up", f"VERSION={ver}"], rails_env("session"))
_, exc, _ = run.join(120)
t_exit = time.monotonic()
time.sleep(0.3)
stop.set()
mon.join(5)
hold.rollback()
hold.close()
res = load.stop()
out = run.result
first = episodes[0][0] if episodes else None
starts = [round(s - first, 1) for s, _ in episodes] if first else []
gaps = [round(episodes[i + 1][0] - episodes[i][1], 1) for i in range(len(episodes) - 1)]
v.note(f"release: exit {out.returncode if out else exc}; boot to first lock wait "
       f"{(first - t_start) if first else float('nan'):.1f}s; waits start at {starts} s; gaps {gaps}; "
       f"first wait to exit {(t_exit - first) if first else float('nan'):.1f}s; longest backend wait {longest['wait']:.1f}s")
v.note(f"load during the release: {res}")
v.check(out is not None and out.returncode != 0 and len(episodes) == 5, "the release fails after five waits")
v.check(first is not None and t_exit - first < 35, "the runner exits within PS-01's 35 s of its first lock wait")
v.check(longest["wait"] < 3.0, "no backend waits on a lock longer than 3 s")
v.check(res["over_10s"] == 0 and res["failed"] == 0, "no request fails or takes over 10 s")

# 3. memory
rss = os.popen(f"ps -o rss= -p {puma.procs[0].pid}").read().strip()
kids = os.popen(f"pgrep -P {puma.procs[0].pid}").read().split()
rss_all = [os.popen(f"ps -o rss= -p {p}").read().strip() for p in [puma.procs[0].pid] + [int(k) for k in kids]]
v.note(f"RSS of a Puma process tree after the load (KiB): {rss_all}")
puma.stop()
v.done()
