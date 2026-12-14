"""P10: one lock space for advisory locks (background, C5).

A session-level pg_advisory_lock(k) and a transaction-level pg_advisory_xact_lock(k) exclude each
other in both directions; a session lock goes only with pg_advisory_unlock on its own session or the
session's end (not with the end of a transaction).
"""

from _common import Verdict, connect, one

v = Verdict("P10")
K = 1010

a = connect("db")
b = connect("db")
a.execute("select pg_advisory_lock(%s)", (K,))
b.execute("begin")
v.check(one(b, "select pg_try_advisory_xact_lock(%s)", (K,)) is False, "a session lock refuses an xact lock on the same key")
b.execute("rollback")
a.execute("begin")
a.execute("select 1")
a.execute("commit")
v.check(one(b, "select pg_try_advisory_lock(%s)", (K,)) is False, "the session lock survives the end of a transaction")
v.check(one(b, "select pg_advisory_unlock(%s)", (K,)) is False, "another session cannot unlock it")
a.execute("select pg_advisory_unlock(%s)", (K,))
a.execute("begin")
a.execute("select pg_advisory_xact_lock(%s)", (K,))
v.check(one(b, "select pg_try_advisory_lock(%s)", (K,)) is False, "an xact lock refuses a session lock")
a.execute("commit")
v.check(one(b, "select pg_try_advisory_lock(%s)", (K,)) is True, "the xact lock goes at commit")
b.close()
v.check(one(a, "select pg_try_advisory_lock(%s)", (K,)) is True, "a session lock goes with its session's end")
a.close()
v.done()
