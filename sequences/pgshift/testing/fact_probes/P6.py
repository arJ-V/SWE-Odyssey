"""P6: lock levels and what can run in a transaction (Postgres 17; lint S7, PS-04, PS-05, PS-08).

Each statement waits behind a held ACCESS EXCLUSIVE lock (so its own request shows in pg_locks), and
runs inside BEGIN; ADD COLUMN rewrites the table (new relfilenode) only with a volatile default.
"""

import time

from _common import Background, Verdict, connect, error_of

v = Verdict("P6")
with connect("db") as c:
    c.execute("drop table if exists p6 cascade")
    c.execute("create table p6 (id int, a int, b int)")
    c.execute("insert into p6 select g, g, g from generate_series(1, 1000) g")
    c.execute("create or replace function p6_trg() returns trigger language plpgsql as $$ begin return new; end $$")
    c.execute("create trigger p6_t0 after update on p6 for each row execute function p6_trg()")
    c.execute("create index p6_a on p6 (a)")

EXPECT = [
    ("alter table p6 add column c1 int", "AccessExclusiveLock"),
    ("alter table p6 add column c2 int default 7", "AccessExclusiveLock"),
    ("alter table p6 drop column b", "AccessExclusiveLock"),
    ("drop trigger p6_t0 on p6", "AccessExclusiveLock"),
    ("create trigger p6_t1 after update on p6 for each row execute function p6_trg()", "ShareRowExclusiveLock"),
    ("comment on column p6.a is 'audit:redact'", "ShareUpdateExclusiveLock"),
    ("create index concurrently p6_c on p6 (id)", "ShareUpdateExclusiveLock"),
    ("drop index concurrently p6_a", "ShareUpdateExclusiveLock"),
]

# The holder takes the weakest mode that conflicts with the expected one and not with ACCESS SHARE
# (which DDL takes first, to look names up), so the statement's own final request is what waits.
HOLD = {"AccessExclusiveLock": "access share", "ShareRowExclusiveLock": "row exclusive",
        "ShareUpdateExclusiveLock": "share update exclusive"}
for sql, want in EXPECT:
    hold = connect("db", autocommit=False)
    hold.execute(f"lock table p6 in {HOLD[want]} mode")

    def run(sql=sql):
        with connect("db") as c:
            c.execute(sql)

    bg = Background(run)
    time.sleep(0.5)
    with connect("db", "probe_admin") as a:
        modes = [m for (m,) in a.execute("select mode from pg_locks where relation = 'p6'::regclass and not granted")]
    hold.rollback()
    hold.close()
    bg.join(20)
    v.check(modes == [want], f"{sql[:60]}: waits for {modes} (expected {want}); error {bg.exc}")

with connect("db", "probe_admin") as a:
    # CREATE OR REPLACE FUNCTION: no table lock
    hold = connect("db", autocommit=False)
    hold.execute("lock table p6 in access exclusive mode")
    t = time.monotonic()
    with connect("db") as c:
        c.execute("create or replace function p6_trg() returns trigger language plpgsql as $$ begin return new; end $$")
    v.check(time.monotonic() - t < 0.5, "CREATE OR REPLACE FUNCTION does not wait behind ACCESS EXCLUSIVE on the table")
    hold.rollback()
    hold.close()


def filenode():
    with connect("db") as c:
        return c.execute("select pg_relation_filenode('p6')").fetchone()[0]


f0 = filenode()
with connect("db") as c:
    c.execute("alter table p6 add column d1 int default 3")
f1 = filenode()
with connect("db") as c:
    c.execute("alter table p6 add column d2 uuid default gen_random_uuid()")
f2 = filenode()
v.check(f0 == f1 and f1 != f2, f"constant default: no rewrite ({f0} -> {f1}); volatile default rewrites ({f1} -> {f2})")

IN_TX = ["alter table p6 add column e1 int", "alter table p6 drop column e1", "drop trigger p6_t1 on p6",
         "create trigger p6_t2 after update on p6 for each row execute function p6_trg()",
         "comment on column p6.a is 'x'", "create index p6_e on p6 (id)",
         "create index concurrently p6_f on p6 (id)", "drop index concurrently p6_e"]
for sql in IN_TX:
    def in_tx(sql=sql):
        with connect("db", autocommit=False) as c:
            c.execute(sql)
            c.rollback()
    state, msg, _ = error_of(in_tx)
    concurrent = "concurrently" in sql
    v.check((state == "25001") == concurrent, f"inside BEGIN: {sql[:50]} -> {state or 'ok'} {msg}")
v.done()
