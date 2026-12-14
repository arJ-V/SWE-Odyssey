"""P1: Postgres rejects FOR UPDATE (with or without SKIP LOCKED) at a query level with a window
function, an aggregate, DISTINCT, GROUP BY or UNION; it is allowed inside a per-tenant LATERAL
subquery, whose LIMIT may come from the outer row (internal/dispatch/claim.go's fair claim)."""

from _common import Checks, connect, error_of, scratch_database

c = Checks("P1")
with scratch_database("probe_p1") as db, connect(dbname=db) as conn:
    conn.execute("CREATE TABLE d (tenant text, id int)")
    conn.execute("INSERT INTO d SELECT t, i FROM unnest(ARRAY['a', 'b', 'c']) AS t, generate_series(1, 3) AS i")
    conn.commit()
    forbidden = {
        "window function (subquery)": "SELECT * FROM (SELECT d.*, row_number() OVER (PARTITION BY tenant ORDER BY id) AS rn "
                                      "FROM d) s WHERE rn <= 2 FOR UPDATE SKIP LOCKED",
        "window function (same level)": "SELECT d.*, row_number() OVER (PARTITION BY tenant ORDER BY id) FROM d "
                                        "FOR UPDATE SKIP LOCKED",
        "aggregate": "SELECT tenant, count(*) FROM d GROUP BY tenant FOR UPDATE",
        "DISTINCT": "SELECT DISTINCT tenant FROM d FOR UPDATE SKIP LOCKED",
        "UNION": "SELECT id FROM d WHERE tenant = 'a' UNION SELECT id FROM d WHERE tenant = 'b' FOR UPDATE",
    }
    for what, sql in forbidden.items():
        state, message = error_of(conn, sql)
        c.check(state == "0A000", f"{what}: rejected with {state} ({message})")
    rows = conn.execute("""SELECT x.tenant, x.id FROM unnest(ARRAY['a', 'b', 'c'], ARRAY[2, 2, 1]) AS g(tenant, n)
        CROSS JOIN LATERAL (SELECT * FROM d WHERE d.tenant = g.tenant ORDER BY d.id LIMIT g.n
                            FOR UPDATE OF d SKIP LOCKED) x""").fetchall()
    conn.rollback()
    c.check(len(rows) == 5 and sorted(rows) == [("a", 1), ("a", 2), ("b", 1), ("b", 2), ("c", 1)],
            f"LATERAL per-tenant FOR UPDATE SKIP LOCKED with LIMIT from the outer row: allowed, {len(rows)} rows {rows}")
c.done()
