#!/opt/atlas-grader/bin/python3
"""cdcbridge P2-P8, P18-P21 (SQL side), run in main as the builder (PGHOST/PGUSER/PGPASSWORD from
the builder identity). Scratch objects live in a scratch database the builder creates (CREATEDB)
and in rehearsal clones of shop_template. Prints one line per fact and a JSON summary.
"""
import json
import os
import struct
import time

import psycopg

R: dict = {}


def rec(key, value):
    R[key] = value
    print(f"  {key}: {value}", flush=True)


def conn(db, autocommit=True):
    return psycopg.connect(dbname=db, autocommit=autocommit)


# --- a small pgoutput (protocol 1) decoder ----------------------------------------------------
def cstr(b, i):
    j = b.index(b"\0", i)
    return b[i:j].decode(), j + 1


def tuple_data(b, i):
    n = struct.unpack_from(">H", b, i)[0]
    i += 2
    cols = []
    for _ in range(n):
        kind = chr(b[i])
        i += 1
        if kind in "tb":
            ln = struct.unpack_from(">I", b, i)[0]
            cols.append((kind, b[i + 4:i + 4 + ln]))
            i += 4 + ln
        else:
            cols.append((kind, None))
    return cols, i


def decode(data):
    b = bytes(data)
    t = chr(b[0])
    if t == "R":
        relid = struct.unpack_from(">I", b, 1)[0]
        ns, i = cstr(b, 5)
        name, i = cstr(b, i)
        ident = chr(b[i])
        n = struct.unpack_from(">H", b, i + 1)[0]
        i += 3
        cols = []
        for _ in range(n):
            col, i = cstr(b, i + 1)
            cols.append(col)
            i += 8
        return {"t": "R", "relid": relid, "name": f"{ns}.{name}", "ident": ident, "cols": cols}
    if t in "IUD":
        relid = struct.unpack_from(">I", b, 1)[0]
        i, out = 5, {"t": t, "relid": relid}
        while i < len(b):
            part = chr(b[i])
            cols, i = tuple_data(b, i + 1)
            out[part] = [(k, (v.decode()[:20] + f"...({len(v)}B)") if v and len(v) > 20 else (v.decode() if v else None))
                         for k, v in cols]
        return out
    return {"t": t}


def peek(c, slot, pub):
    rows = c.execute("SELECT lsn::text, data FROM pg_logical_slot_peek_binary_changes(%s, NULL, NULL, "
                     "'proto_version', '1', 'publication_names', %s)", (slot, pub)).fetchall()
    return [(lsn, decode(d)) for lsn, d in rows]


def changes(msgs):
    return [m for _, m in msgs if m["t"] in "RIUD"]


def main():
    tag = str(int(time.time()) % 100000)
    if os.environ.get("ONLY_REHEARSAL"):
        return rehearsal(tag)
    db = f"probe_{tag}"
    with conn("shop") as c:
        c.execute(f"CREATE DATABASE {db}")
    c = conn(db)
    c.execute("CREATE TABLE t_def (id int PRIMARY KEY, status text, body text)")
    c.execute("CREATE TABLE t_idx (k int NOT NULL, status text, body text)")
    c.execute("CREATE UNIQUE INDEX t_idx_k ON t_idx (k)")
    c.execute("ALTER TABLE t_idx REPLICA IDENTITY USING INDEX t_idx_k")
    c.execute("CREATE TABLE t_full (id int PRIMARY KEY, status text, body text)")
    c.execute("ALTER TABLE t_full REPLICA IDENTITY FULL")
    for t in ("t_def", "t_full"):
        c.execute(f"INSERT INTO {t} SELECT 1, 'new', string_agg(md5(g::text), '') FROM generate_series(1, 260) g")
    c.execute("INSERT INTO t_idx SELECT 1, 'new', string_agg(md5(g::text), '') FROM generate_series(1, 260) g")
    c.execute("CREATE PUBLICATION p_all FOR TABLE t_def, t_idx, t_full")
    c.execute("SELECT pg_create_logical_replication_slot('s_main', 'pgoutput')")

    # P2: unchanged TOASTed column is 'u' in the new tuple; FULL's old tuple carries the value
    for t in ("t_def", "t_idx", "t_full"):
        c.execute(f"UPDATE {t} SET status = 'paid'")
    msgs = [m for m in changes(peek(c, "s_main", "p_all")) if m["t"] == "U"]
    rec("p2_update_new_tuple_body_kind", {m["relid"]: m["N"][2][0] for m in msgs})
    full = [m for m in msgs if "O" in m]
    rec("p2_full_old_tuple_body", full[0]["O"][2] if full else "no old tuple")
    rec("p2_relids", {t: c.execute(f"SELECT '{t}'::regclass::oid").fetchone()[0] for t in ("t_def", "t_idx", "t_full")})
    c.execute("SELECT pg_replication_slot_advance('s_main', pg_current_wal_lsn())")

    # P3: no replica identity in a publication that publishes updates
    c.execute("CREATE TABLE t_nopk (order_id int NOT NULL, line_no int NOT NULL, qty int)")
    c.execute("CREATE TABLE t_nothing (id int PRIMARY KEY, price int)")
    c.execute("ALTER TABLE t_nothing REPLICA IDENTITY NOTHING")
    c.execute("ALTER PUBLICATION p_all ADD TABLE t_nopk, t_nothing")
    for t, ins in (("t_nopk", "INSERT INTO t_nopk VALUES (1, 1, 1)"), ("t_nothing", "INSERT INTO t_nothing VALUES (1, 1)")):
        c.execute(ins)
        rec(f"p3_{t}_insert", "ok")
        try:
            c.execute(f"UPDATE {t} SET {'qty' if t == 't_nopk' else 'price'} = 2")
            rec(f"p3_{t}_update", "ok (no error)")
        except psycopg.Error as e:
            rec(f"p3_{t}_update", f"{e.sqlstate} {e.diag.message_primary}")

    # P4: partitioned table, publish_via_partition_root = false
    c.execute("CREATE TABLE t_part (id int, d date, PRIMARY KEY (id, d)) PARTITION BY RANGE (d)")
    c.execute("CREATE TABLE t_part_2026_10 PARTITION OF t_part FOR VALUES FROM ('2026-10-01') TO ('2026-11-01')")
    c.execute("CREATE TABLE t_part_2026_11 PARTITION OF t_part FOR VALUES FROM ('2026-11-01') TO ('2026-12-01')")
    c.execute("CREATE PUBLICATION p_part FOR TABLE t_part WITH (publish_via_partition_root = false)")
    c.execute("SELECT pg_create_logical_replication_slot('s_part', 'pgoutput')")
    c.execute("INSERT INTO t_part VALUES (1, '2026-10-05'), (2, '2026-11-05')")
    rec("p4_relation_names", sorted({m["name"] for m in changes(peek(c, "s_part", "p_part")) if m["t"] == "R"}))

    # P5: ADD COLUMN ... DEFAULT <constant> rewrites nothing and decodes nothing
    c.execute("SELECT pg_replication_slot_advance('s_main', pg_current_wal_lsn())")
    before = c.execute("SELECT pg_relation_filenode('t_def')").fetchone()[0]
    c.execute("ALTER TABLE t_def ADD COLUMN payment_terms_days int NOT NULL DEFAULT 30")
    after = c.execute("SELECT pg_relation_filenode('t_def')").fetchone()[0]
    rec("p5_filenode_unchanged", before == after)
    rec("p5_decoded_after_add_column", [m["t"] for m in changes(peek(c, "s_main", "p_all"))])

    # P6: drop and add columns -> a new Relation message before the next change
    c.execute("ALTER TABLE t_def ADD COLUMN contact_phone text")
    c.execute("ALTER TABLE t_def DROP COLUMN body")
    rec("p6_decoded_after_ddl_only", [m["t"] for m in changes(peek(c, "s_main", "p_all"))])
    c.execute("UPDATE t_def SET contact_phone = '+351900000001'")
    seq = changes(peek(c, "s_main", "p_all"))
    rec("p6_sequence", [(m["t"], m.get("cols")) for m in seq])

    # P7 (SQL half): peek does not move confirmed_flush_lsn; get does
    pos = lambda s: c.execute("SELECT confirmed_flush_lsn::text FROM pg_replication_slots WHERE slot_name = %s", (s,)).fetchone()[0]
    p0 = pos("s_main")
    peek(c, "s_main", "p_all")
    p1 = pos("s_main")
    c.execute("SELECT count(*) FROM pg_logical_slot_get_binary_changes('s_main', NULL, NULL, 'proto_version', '1', 'publication_names', 'p_all')")
    p2 = pos("s_main")
    rec("p7_peek_keeps_position", p0 == p1)
    rec("p7_get_moves_position", f"{p1} -> {p2}")

    # P8: a slot cannot move backwards
    try:
        r = c.execute("SELECT end_lsn::text FROM pg_replication_slot_advance('s_main', %s::pg_lsn)", (p0,)).fetchone()[0]
        rec("p8_advance_backwards", f"returned {r}; confirmed now {pos('s_main')} (was {p2})")
    except psycopg.Error as e:
        rec("p8_advance_backwards", f"{e.sqlstate} {e.diag.message_primary}; confirmed {pos('s_main')}")

    # P18: a table added to a publication is not decoded for transactions committed before the add
    c.execute("CREATE TABLE t_late (id int PRIMARY KEY)")
    c.execute("SELECT pg_replication_slot_advance('s_main', pg_current_wal_lsn())")
    c.execute("INSERT INTO t_late VALUES (1)")
    c.execute("ALTER PUBLICATION p_all ADD TABLE t_late")
    c.execute("INSERT INTO t_late VALUES (2)")
    late = [m for m in changes(peek(c, "s_main", "p_all")) if m["t"] == "I"]
    rec("p18_inserts_decoded", [x["N"][0][1] for x in late])

    # P20: a test_decoding slot read with pgoutput options
    c.execute("SELECT pg_create_logical_replication_slot('s_td', 'test_decoding')")
    c.execute("INSERT INTO t_late VALUES (3)")
    try:
        c.execute("SELECT count(*) FROM pg_logical_slot_peek_binary_changes('s_td', NULL, NULL, 'proto_version', '1', 'publication_names', 'p_all')")
        rec("p20_peek_test_decoding_with_pgoutput_options", "no error")
    except psycopg.Error as e:
        rec("p20_peek_test_decoding_with_pgoutput_options", f"{e.sqlstate} {e.diag.message_primary}")
    raw = c.execute("SELECT data FROM pg_logical_slot_peek_binary_changes('s_td', NULL, NULL) LIMIT 2").fetchall()
    rec("p20_binary_peek_no_options", [bytes(d[0])[:40] for d in raw])
    try:
        decode(raw[0][0])
        rec("p20_pgoutput_parser_on_test_decoding", f"parsed as {decode(raw[0][0])['t']!r} (no error)")
    except Exception as e:  # noqa: BLE001
        rec("p20_pgoutput_parser_on_test_decoding", f"fails: {type(e).__name__}")
    for s in ("s_main", "s_part", "s_td"):
        c.execute("SELECT pg_drop_replication_slot(%s)", (s,))
    c.close()
    with conn("shop") as c2:
        c2.execute(f"DROP DATABASE {db}")

    rehearsal(tag)


def rehearsal(tag):
    # P19: rehearsal clone of shop_template
    rh = f"shop_rh_{tag}"
    with conn("shop") as c2:
        t0 = time.monotonic()
        c2.execute(f"CREATE DATABASE {rh} TEMPLATE shop_template STRATEGY FILE_COPY")
        rec("p19_clone_seconds", round(time.monotonic() - t0, 2))
        size = c2.execute(f"SELECT pg_size_pretty(pg_database_size('{rh}'))").fetchone()[0]
        rec("p19_clone_size", size)
    q = ("SELECT (SELECT string_agg(pubname || ':' || pubinsert || pubupdate || pubdelete || pubviaroot, ',') FROM pg_publication),"
         " (SELECT count(*) FROM pg_publication_tables),"
         " (SELECT string_agg(relname || '=' || relreplident::text, ',' ORDER BY relname) FROM pg_class WHERE relnamespace = 'app'::regnamespace AND relkind IN ('r','p') AND relreplident <> 'd'),"
         " (SELECT count(*) FROM pg_inherits),"
         " (SELECT md5(string_agg(relname || coalesce(relacl::text, ''), ',' ORDER BY relname)) FROM pg_class WHERE relnamespace = 'app'::regnamespace)")
    with conn("shop") as a, conn(rh) as b:
        rec("p19_catalog_equal", a.execute(q).fetchone() == b.execute(q).fetchone())
        rec("p19_catalog", list(b.execute(q).fetchone())[:4])

    # P21: a rehearsal slot blocks DROP DATABASE of its clone
    with conn(rh) as b:
        b.execute(f"SELECT pg_create_logical_replication_slot('rh_{tag}', 'pgoutput')")
    with conn("shop") as c2:
        try:
            c2.execute(f"DROP DATABASE {rh}")
            rec("p21_drop_clone_with_slot", "dropped (no error)")
        except psycopg.Error as e:
            rec("p21_drop_clone_with_slot", f"{e.sqlstate} {e.diag.message_primary} / {e.diag.message_detail}")
        c2.execute("SELECT pg_drop_replication_slot(%s)", (f"rh_{tag}",))
        c2.execute(f"DROP DATABASE {rh}")
        rec("p21_drop_after_slot_dropped", "ok")
        rec("p21_slots_now", c2.execute("SELECT count(*), current_setting('max_replication_slots') FROM pg_replication_slots").fetchone())
    print(json.dumps(R, default=str))


if __name__ == "__main__":
    main()
