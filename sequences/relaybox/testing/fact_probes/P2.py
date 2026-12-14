"""P2: FOR UPDATE SKIP LOCKED returns at once without the rows another open transaction has
locked; a plain FOR UPDATE waits for them."""

import time

from _common import Checks, connect, error_of, scratch_database

c = Checks("P2")
with scratch_database("probe_p2") as db, connect(dbname=db) as holder, connect(dbname=db) as other:
    holder.execute("CREATE TABLE d (id int PRIMARY KEY)")
    holder.execute("INSERT INTO d SELECT generate_series(1, 5)")
    holder.commit()
    holder.execute("SELECT id FROM d WHERE id <= 3 FOR UPDATE")  # three rows locked, transaction open
    started = time.monotonic()
    rows = [r[0] for r in other.execute("SELECT id FROM d ORDER BY id FOR UPDATE SKIP LOCKED").fetchall()]
    elapsed = time.monotonic() - started
    other.rollback()
    c.check(rows == [4, 5] and elapsed < 1, f"SKIP LOCKED returned {rows} in {elapsed:.3f}s")
    other.execute("SET statement_timeout = '2s'")
    started = time.monotonic()
    state, message = error_of(other, "SELECT id FROM d ORDER BY id FOR UPDATE")
    elapsed = time.monotonic() - started
    c.check(state == "57014" and elapsed >= 1.9,
            f"plain FOR UPDATE waited {elapsed:.1f}s until the statement timeout cancelled it ({state}: {message})")
    holder.rollback()
c.done()
