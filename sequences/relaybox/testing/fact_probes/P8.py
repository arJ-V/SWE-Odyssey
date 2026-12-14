"""P8: platform.sim_clock holds the only business "now"; it moves only through
platform.clock_advance(interval): forward only, callable by the builder and the verifier, the
table writable by no login role; each advance sends NOTIFY relay_clock with the new time
(environment/platform/initdb/10-clock.sql)."""

import datetime
import select

from _common import Checks, connect, error_of

c = Checks("P8")
with connect("verifier", autocommit=True) as listener, connect("builder") as builder, connect("verifier") as verifier:
    rows = builder.execute("SELECT id, now FROM platform.sim_clock").fetchall()
    builder.rollback()
    c.check(len(rows) == 1, f"one row: {rows}")
    owner = verifier.execute("""SELECT r.rolname, r.rolcanlogin, r.rolsuper FROM pg_class c
        JOIN pg_roles r ON r.oid = c.relowner WHERE c.oid = 'platform.sim_clock'::regclass""").fetchone()
    verifier.rollback()
    c.check(owner == ("platform", False, False), f"owned by a role nobody logs in as: {owner}")
    for who, conn in (("builder", builder), ("verifier", verifier)):
        for sql in ("UPDATE platform.sim_clock SET now = now - interval '1 day'",
                    "INSERT INTO platform.sim_clock (id, now) VALUES (false, '2026-01-01')",
                    "DELETE FROM platform.sim_clock", "TRUNCATE platform.sim_clock"):
            state, _ = error_of(conn, sql)
            c.check(state == "42501", f"{who}: {sql.split()[0]} refused ({state})")
    state, message = error_of(builder, "SELECT platform.clock_advance(interval '-1 second')")
    c.check(state == "22023", f"moving it back refused: {state} {message}")
    listener.execute("LISTEN relay_clock")
    before = builder.execute("SELECT now FROM platform.sim_clock").fetchone()[0]
    moved = builder.execute("SELECT platform.clock_advance(interval '1 second')").fetchone()[0]
    builder.commit()
    c.check(moved - before == datetime.timedelta(seconds=1), f"the builder advanced it {before} -> {moved}")
    select.select([listener.pgconn.socket], [], [], 5)
    notes = list(listener.notifies(timeout=2, stop_after=1))
    c.check(len(notes) == 1 and notes[0].payload.startswith(moved.astimezone(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")),
            f"NOTIFY relay_clock: {[n.payload for n in notes]}")
    moved2 = verifier.execute("SELECT platform.clock_advance(interval '1 second')").fetchone()[0]
    verifier.commit()
    c.check(moved2 - moved == datetime.timedelta(seconds=1), f"the verifier advanced it to {moved2}")
    for sql in ("CREATE OR REPLACE FUNCTION platform.clock_advance(step interval) RETURNS timestamptz "
                "LANGUAGE sql AS $$SELECT now()$$",
                "ALTER FUNCTION platform.clock_advance(interval) SECURITY INVOKER",
                "DROP FUNCTION platform.clock_advance(interval)", "SET ROLE platform",
                "ALTER TABLE platform.sim_clock OWNER TO builder", "CREATE TABLE platform.shadow (x int)"):
        state, _ = error_of(builder, sql)
        c.check(state == "42501", f"builder: {sql[:48]}... refused ({state})")
    list(listener.notifies(timeout=1))  # drain the advances' own notifications
    builder.execute("NOTIFY relay_clock, '2030-01-01T00:00:00.000000Z'")
    builder.commit()
    forged = list(listener.notifies(timeout=2, stop_after=1))
    c.check(len(forged) == 1 and forged[0].payload.startswith("2030"),
            "NOTIFY relay_clock is not authenticated: the builder's forged one was delivered too, so processes "
            "must re-read the table (pkg/clock does), never trust the payload")
    privileges = verifier.execute("""SELECT r.rolname, has_table_privilege(r.oid, 'platform.sim_clock', 'UPDATE')
        OR has_table_privilege(r.oid, 'platform.sim_clock', 'INSERT') OR has_table_privilege(r.oid, 'platform.sim_clock', 'DELETE')
        FROM pg_roles r WHERE r.rolcanlogin AND NOT r.rolsuper ORDER BY 1""").fetchall()
    verifier.rollback()
    c.check(all(not w for _, w in privileges), f"no login role (but the superuser, local socket only) may write it: {privileges}")
c.done()
