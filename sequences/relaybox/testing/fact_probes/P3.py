"""P3: ALTER TYPE ... ADD VALUE runs in a transaction block, but the new value cannot be used in
that transaction (SQLSTATE 55P04, "unsafe use of new value"); after the commit it can."""

from _common import Checks, connect, error_of, scratch_database

c = Checks("P3")
with scratch_database("probe_p3") as db, connect(dbname=db) as conn:
    conn.execute("CREATE TYPE delivery_state AS ENUM ('pending', 'succeeded')")
    conn.execute("CREATE TABLE d (state delivery_state)")
    conn.commit()
    conn.execute("ALTER TYPE delivery_state ADD VALUE 'skipped'")
    c.check(True, "ALTER TYPE ... ADD VALUE inside a transaction block: allowed")
    try:
        conn.execute("INSERT INTO d VALUES ('skipped')")
        state, message = None, "the insert succeeded"
    except Exception as exc:  # noqa: BLE001
        state, message = getattr(exc, "sqlstate", None), str(exc).splitlines()[0]
    conn.rollback()
    c.check(state == "55P04", f"using the new value in the same transaction: {state} ({message})")
    conn.execute("ALTER TYPE delivery_state ADD VALUE 'skipped'")
    conn.commit()
    conn.execute("INSERT INTO d VALUES ('skipped')")
    conn.commit()
    c.check(conn.execute("SELECT count(*) FROM d WHERE state = 'skipped'").fetchone()[0] == 1,
            "after the commit the value can be used")
c.done()
