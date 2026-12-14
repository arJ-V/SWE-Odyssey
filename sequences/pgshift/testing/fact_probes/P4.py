"""P4: DDL waits in the lock queue (PS-01, PS-05, PS-08).

A REPEATABLE READ transaction that has read a table (ACCESS SHARE); ALTER TABLE ... ADD COLUMN in a
second session waits; a plain SELECT in a third session queues behind the ALTER; with lock_timeout
= 2s the ALTER gives up with 55P03 and the queued SELECT then runs at once.
"""

import time

from _common import Background, Verdict, connect, error_of, one

v = Verdict("P4")
with connect("db") as c:
    c.execute("drop table if exists p4")
    c.execute("create table p4 (id int)")
    c.execute("insert into p4 values (1)")

holder = connect("db", autocommit=False)
holder.execute("set transaction isolation level repeatable read")
one(holder, "select count(*) from p4")


def alter(timeout: str | None):
    with connect("db") as c:
        if timeout:
            c.execute(f"set lock_timeout = '{timeout}'")
        c.execute("alter table p4 add column c int")


def select():
    with connect("db") as c:
        c.execute("set statement_timeout = '20s'")
        one(c, "select count(*) from p4")


a = Background(error_of, lambda: alter("2s"))
time.sleep(0.3)
s = Background(select)
time.sleep(1.0)
with connect("db", "probe_admin") as adm:
    waits = adm.execute("select mode, granted from pg_locks where relation = 'p4'::regclass order by granted desc, mode").fetchall()
v.check(s.alive() and ("AccessExclusiveLock", False) in waits and ("AccessShareLock", False) in waits,
        f"the SELECT queues behind the waiting ALTER: {waits}")
(state, msg, secs), _, _ = a.join(10)
_, sexc, sel = s.join(10)
v.check(state == "55P03" and 1.9 <= secs <= 2.5, f"the ALTER gives up: {state} '{msg}' after {secs:.2f}s")
v.check(sexc is None and sel < 2.6, f"the queued SELECT then runs ({sel:.2f}s in all)")
holder.rollback()
holder.close()
v.done()
