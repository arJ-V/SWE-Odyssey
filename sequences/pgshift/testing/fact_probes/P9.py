"""P9: transaction-local settings (PS-05, PS-08).

set_config('crateline.actor', $1, true) lasts until the end of the transaction and a trigger in it
sees it; current_setting('crateline.actor', true) is NULL when never set in the session, '' after a
RESET, and also '' after a transaction-local set has ended (the placeholder stays defined).
Through crateline_tx a transaction-local set reaches no other client.
"""

from _common import Verdict, connect, one

v = Verdict("P9")
with connect("db") as c:
    c.execute("drop table if exists p9, p9_seen")
    c.execute("create table p9 (id int)")
    c.execute("create table p9_seen (actor text)")
    c.execute("""create or replace function p9_trg() returns trigger language plpgsql as $$
                 begin insert into p9_seen values (current_setting('crateline.actor', true)); return new; end $$""")
    c.execute("create trigger p9_t after insert on p9 for each row execute function p9_trg()")

with connect("db") as c:
    never = one(c, "select current_setting('crateline.actor', true)")
    c.execute("begin")
    c.execute("select set_config('crateline.actor', %s, true)", ("key:42",))
    c.execute("insert into p9 values (1)")
    inside = one(c, "select current_setting('crateline.actor', true)")
    c.execute("commit")
    after = one(c, "select current_setting('crateline.actor', true)")
    seen = one(c, "select actor from p9_seen")
    c.execute("set crateline.actor = 'x'")
    c.execute("reset crateline.actor")
    after_reset = one(c, "select current_setting('crateline.actor', true)")
v.check(never is None, f"never set in the session: {never!r}")
v.check(inside == "key:42" and seen == "key:42", f"inside the transaction {inside!r}; the trigger saw {seen!r}")
v.check(after == "", f"after the transaction ends: {after!r} (the placeholder stays, empty)")
v.check(after_reset == "", f"after SET and RESET: {after_reset!r}")

with connect("tx") as c:
    c.execute("begin")
    c.execute("select set_config('crateline.actor', 'key:7', true)")
    c.execute("commit")
    leaked = [one(c, "select current_setting('crateline.actor', true)") for _ in range(10)]
v.check(all(x in (None, "") for x in leaked), f"through crateline_tx the local set reaches no later transaction: {set(leaked)}")
v.done()
