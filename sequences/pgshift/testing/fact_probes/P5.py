"""P5: concurrent builds and IF NOT EXISTS (background H1b; PS-01's outside-a-transaction probe).

  1. CREATE INDEX CONCURRENTLY under lock_timeout = 2s while an older REPEATABLE READ snapshot is
     open (on another table): 55P03 during the wait for old snapshots, index left INVALID.
  2. CIC ... IF NOT EXISTS of that name: NOTICE "already exists, skipping"; still INVALID.
  3. A build whose backend is terminated during its wait: INVALID.
  4. IF NOT EXISTS while another session is still building that name: skips at once.
  5. PS-01's premise: a READ COMMITTED transaction that holds ACCESS SHARE on another table (a lock,
     no snapshot) does not hold a concurrent build back.
"""

import time

from _common import Background, Verdict, connect, error_of, one

v = Verdict("P5")

with connect("db") as c:
    c.execute("drop table if exists p5, p5_other")
    c.execute("create table p5 (id int, x int)")
    c.execute("insert into p5 select g, g % 97 from generate_series(1, 20000) g")
    c.execute("create table p5_other (id int)")


def validity(name: str):
    with connect("db") as c:
        return one(c, "select indisvalid from pg_index where indexrelid = to_regclass(%s)", (name,))


snap = connect("db", autocommit=False)
snap.execute("set transaction isolation level repeatable read")
one(snap, "select count(*) from p5_other")


def cic_with_timeout():
    with connect("db") as c:
        c.execute("set lock_timeout = '2s'")
        c.execute("create index concurrently p5_a on p5 (x)")


state, msg, secs = error_of(cic_with_timeout)
v.check(state == "55P03" and validity("p5_a") is False,
        f"CIC with lock_timeout 2s behind an old snapshot: {state} '{msg}' after {secs:.2f}s; p5_a valid = {validity('p5_a')}")

notices = []
with connect("db") as c:
    c.add_notice_handler(lambda d: notices.append(d.message_primary))
    c.execute("set lock_timeout = '2s'")
    t = time.monotonic()
    c.execute("create index concurrently if not exists p5_a on p5 (x)")
    took = time.monotonic() - t
v.check(any("already exists, skipping" in n for n in notices) and validity("p5_a") is False,
        f"IF NOT EXISTS skips the INVALID index ({notices}, {took:.2f}s); still invalid")


def cic_plain(name):
    with connect("db") as c:
        c.execute(f"create index concurrently {name} on p5 (x)")


builder = Background(cic_plain, "p5_b")
time.sleep(1.5)
with connect("db", "probe_admin") as a:
    pid = one(a, "select pid from pg_stat_activity where query like 'create index concurrently p5_b%%'")
    a.execute("select pg_terminate_backend(%s)", (pid,))
builder.join(10)
v.check(validity("p5_b") is False, f"a build whose backend is terminated during its wait leaves the index INVALID ({validity('p5_b')})")

building = Background(cic_plain, "p5_c")
time.sleep(1.5)
notices = []


def second_build():
    with connect("db") as c:
        c.add_notice_handler(lambda d: notices.append(d.message_primary))
        c.execute("set lock_timeout = '2s'")
        c.execute("create index concurrently if not exists p5_c on p5 (x)")


state, msg, took = error_of(second_build)
with connect("db", "probe_admin") as a:
    v.note(f"IF NOT EXISTS while another session builds p5_c: {state or 'ok'} {msg} after {took:.2f}s, notices {notices}")
if state == "55P03":
    v.narrower("CIC IF NOT EXISTS of a name another session is still building does not skip: it waits for that "
               "build's SHARE UPDATE EXCLUSIVE lock on the table (here 55P03 at the 2 s lock_timeout), and skips "
               "only once the first build has finished or failed")
else:
    v.check(any("already exists, skipping" in n for n in notices) and building.alive(),
            f"IF NOT EXISTS while another session builds that name: skips in {took:.2f}s ({notices})")
snap.rollback()
snap.close()
building.join(30)
notices = []
with connect("db") as c:
    c.add_notice_handler(lambda d: notices.append(d.message_primary))
    c.execute("create index concurrently if not exists p5_c on p5 (x)")
v.note(f"the first build of p5_c then finishes: valid = {validity('p5_c')}; IF NOT EXISTS now: {notices}")

# 5. a lock and no snapshot
holder = connect("db", autocommit=False)
holder.execute("lock table p5_other in access share mode")
with connect("db") as c:
    c.execute("set lock_timeout = '2s'")
    t = time.monotonic()
    c.execute("create index concurrently p5_d on p5 (id)")
    took = time.monotonic() - t
v.check(validity("p5_d") is True and took < 2,
        f"a READ COMMITTED transaction holding ACCESS SHARE on another table does not hold CIC back ({took:.2f}s)")
holder.rollback()
holder.close()
v.done()
