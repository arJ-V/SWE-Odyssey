#!/usr/bin/env python3
"""cdcbridge's production, generated in the image's `production` stage (SEQUENCE.md 2.5, 4.2).

Drives a postmaster and the base release's own cdcctl through 2024-03-01 .. 2026-11-30, then writes
/out: pgdata.tar.zst and production.meta (for the db image), warehouse.duckdb (for platform-data),
truth/ (LSN-free expectations for graders), SHA256SUMS and production.lock. Then restores its own
tarball and checks that every slot, the backlog and the DR window came back identical.
"""
import datetime as dt
import hashlib
import json
import os
import random
import shutil
import subprocess
import sys
import time
import pickle
from types import SimpleNamespace

import duckdb

sys.path.insert(0, "/gen")
from infra import DR_WAREHOUSE, OUT, TABLES, WAREHOUSE, Driver, Postgres, drained, duck, log  # noqa: E402
from world import (BLACK_FRIDAY, CATALOGUE_IMPORT, DRILL, END, MASK_ROTATION, SHOP_DDL, START, World, at, e164,  # noqa: E402
                   email_v2, money)

STATE = "/gen-state/state.pkl"
HISTORY_END = dt.date(2026, 11, 20)


def spread(count, first: dt.date, last: dt.date):
    """`count` distinct days spread evenly over [first, last]."""
    n = (last - first).days
    return {first + dt.timedelta(days=int(k * n / count)) for k in range(count)}


def setup(pg):
    os.makedirs(OUT, exist_ok=True)
    os.makedirs(os.path.dirname(DR_WAREHOUSE), exist_ok=True)
    pg.initdb()
    pg.start()
    pg.psql_file("/gen/shop.sql")
    conn = pg.connect("shop")
    r = random.Random(20261130)
    w = World(r, conn)

    # --- before the bridge: the shop's first six months on this database --------------------------
    for pid in range(1, 901):
        w.new_product(at(dt.date(2023, 9, 1), 6), pid)
    w.ids["product"] = 900
    day = dt.date(2023, 9, 1)
    while day < START:
        for k in range(16):
            w.new_customer(at(day, 9, k))
        for k in range(r.choice([2, 3, 3, 4, 5])):
            w.contract(day, at(day, 10, k))
        for k in range(2):
            w.new_override(day, at(day, 11, k))
        for cid, kind in sorted(w.contract_events.pop(day, [])):
            w.contract_event(cid, kind, day, at(day, 12))
        day += dt.timedelta(days=1)
    log(f"pre-history: {len(w.customers)} customers, {len(w.contracts)} contracts, {len(w.products)} products")

    # --- 2024-03-01: the bridge is deployed ---------------------------------------------------------
    conn.execute("SELECT pg_create_logical_replication_slot('cdcbridge_main', 'pgoutput')")
    conn.execute("SELECT pg_create_logical_replication_slot('cdcbridge_dr', 'pgoutput')")
    conn.execute("SELECT pg_create_logical_replication_slot('ledger_audit', 'test_decoding')")
    for n, name, kind, when in [(1, "publish_core_tables", "add_table", "2024-02-12"), (2, "publish_finance", "add_table", "2024-02-19"),
                                (3, "publish_support", "add_table", "2024-02-26"), (4, "publish_catalogue", "add_table", "2024-02-28"),
                                (5, "publish_insert_update", "set_publish", "2024-02-29")]:
        conn.execute("INSERT INTO cdc_state.ops_applied VALUES (%s, %s, %s, %s)", (n, name, kind, f"{when} 14:00:00+00"))
    system_id = conn.execute("SELECT system_identifier::text FROM pg_control_system()").fetchone()[0]
    main = Driver("main", "cdcbridge_main", WAREHOUSE)
    dr = Driver("dr", "cdcbridge_dr", DR_WAREHOUSE)
    main.run(at(START), "wh", "init", WAREHOUSE)
    dr.run(at(START), "wh", "init", DR_WAREHOUSE)
    def seed_meta(c):
        c.execute("INSERT INTO meta.production VALUES (?, 'fernbrook-production')", [system_id])
        c.execute("""
            INSERT INTO meta.mask_keys VALUES (1, 'current', DATE '2024-01-15', NULL);
            INSERT INTO meta.mask_settings VALUES ('email', 'email-v1', DATE '2024-01-15'), ('phone', 'e164-v1', DATE '2024-01-15'),
                                                  ('name', 'name-v1', DATE '2024-01-15');
        """)
    duck(seed_meta)
    for t in TABLES:
        main.run(at(START, 0, 30), "bootstrap", "--table", t)
        dr.run(at(START, 0, 30), "bootstrap", "--table", t)
    legacy_import()
    log("bridge deployed, tables bootstrapped, legacy import loaded")

    # --- planned once-only events ---------------------------------------------------------------------
    day_n = (END - START).days
    plan = {
        "invoice_delete": spread(61, START + dt.timedelta(days=40), END - dt.timedelta(days=20)),
        "payment_purge": spread(23, START + dt.timedelta(days=60), END - dt.timedelta(days=15)),
        "refund_delete": spread(9, START + dt.timedelta(days=90), END - dt.timedelta(days=30)),
        "address_delete": spread(340, START + dt.timedelta(days=5), END - dt.timedelta(days=5)),
        "contract_purge": spread(208, dt.date(2026, 2, 1), dt.date(2026, 11, 20)),
        "scrub": sorted(spread(9, dt.date(2025, 3, 1), dt.date(2026, 1, 20))),
    }
    scrub_purge_days = [dt.date(2026, 3, 16), dt.date(2026, 5, 11), dt.date(2026, 7, 20), dt.date(2026, 9, 30)]
    scrubbed, scrub_purge = [], []
    drill = {}
    ticket_1126 = []
    lsn_0500 = None

    st = SimpleNamespace(w=w, plan=plan, scrub_purge_days=scrub_purge_days, scrubbed=scrubbed, scrub_purge=scrub_purge,
                         drill=drill, ticket_1126=ticket_1126, lsn_0500=lsn_0500, system_id=system_id, day=START)
    return st, main, dr


def run(pg, st, main, dr, conn, last):
    while st.day <= last:
        if one_day(st, main, dr, conn, st.day):
            return True
        st.day += dt.timedelta(days=1)
    return False


def checkpoint(pg, st, main, dr, conn):
    """End of the history phase: a clean stop the late phase resumes from (a cached image layer)."""
    conn.execute("SELECT slot_name, pg_replication_slot_advance(slot_name, confirmed_flush_lsn) FROM pg_replication_slots")
    conn.execute("CHECKPOINT")
    main.close()
    dr.close()
    conn.close()
    st.w.c = None
    with open(STATE, "wb") as f:
        pickle.dump(st, f)
    pg.stop()
    log(f"history phase done through {st.day - dt.timedelta(days=1)}: {st.w.txns} shop transactions")


def resume():
    pg = Postgres()
    pg.start()
    with open(STATE, "rb") as f:
        st = pickle.load(f)
    conn = pg.connect("shop")
    st.w.c = conn
    main = Driver("main", "cdcbridge_main", WAREHOUSE)
    dr = Driver("dr", "cdcbridge_dr", DR_WAREHOUSE)
    return pg, st, main, dr, conn


def one_day(st, main, dr, conn, day):
    """One simulated day of the shop and its jobs. True at the end (2026-11-30 06:00)."""
    w, r, plan = st.w, st.w.r, st.plan
    scrub_purge_days, scrubbed, scrub_purge, ticket_1126 = st.scrub_purge_days, st.scrubbed, st.scrub_purge, st.ticket_1126
    i = (day - START).days
    if day > START:
        main.run(at(day, 2), "dump", "run", "--date", day.isoformat())
    if day == CATALOGUE_IMPORT:
        w.tx(("ALTER TABLE app.products REPLICA IDENTITY NOTHING", None),
             ("DROP PUBLICATION cdc_main", None),
             ("CREATE PUBLICATION cdc_main FOR TABLE app.invoices, app.invoice_lines, app.payments, app.refunds, "
              "app.support_tickets, app.contracts, app.contract_events, app.addresses, app.price_lists "
              "WITH (publish = 'insert, update', publish_via_partition_root = false)", None),
             ("ALTER PUBLICATION cdc_main OWNER TO shop_owner", None))
        log("2025-02-03: catalogue import; publication rebuilt without products")
    if day == MASK_ROTATION:
        duck(lambda c: c.execute("""
            UPDATE meta.mask_keys SET state = 'retired', retired_on = DATE '2025-06-30' WHERE version = 1;
            INSERT INTO meta.mask_keys VALUES (2, 'current', DATE '2025-07-01', NULL);
            UPDATE meta.mask_settings SET normalizer = 'email-v2', since = DATE '2025-07-01' WHERE kind = 'email';
        """))
        main.run(at(day, 1, 30), "resync", "--table", "support_tickets")
        log("2025-07-01: mask key v2, email-v2, support tickets resynced")
    if day == SHOP_DDL:
        shop_ddl(w, day)

    # capture run, 03:00
    caps = w.pending_capture.pop(day, [])
    if day == DRILL:
        from late import run_drill
        st.drill = run_drill(w, main, day, caps)
    else:
        for j, pid in enumerate(caps):
            w.capture(pid, at(day, 3) + dt.timedelta(seconds=5 * j), day, fail_ok=day != DRILL + dt.timedelta(days=1))
    if day == END:
        from late import end_morning
        end_morning(w, day)
        st.lsn_0500 = conn.execute("SELECT pg_current_wal_lsn()::text").fetchone()[0]
        conn.execute("SELECT count(*) FROM pg_logical_slot_get_changes('ledger_audit', %s::pg_lsn, NULL)", (st.lsn_0500,))
        for k in range(6):
            w.ticket(day, at(day, 5, 10 + 5 * k))
        main.run(at(day, 6), "sync-once")
        drained(conn, "cdcbridge_main")
        return True

    # the business day
    for k in range(r.choice([1, 2, 3, 4, 5]) if day > START else 0):
        w.new_customer(at(day, 8, k))
    n_orders = 430 if day == BLACK_FRIDAY else r.randrange(14, 32)
    for k in range(n_orders):
        w.order(day, at(day, 8) + dt.timedelta(seconds=int(43200 * k / n_orders)))
    for oid, placed in w.orders_open.pop(day, []):
        pass  # shipping happens in the warehouse system; orders are not published
    if day == dt.date(2026, 11, 26):
        for k in range(150):
            tid, cust = w.ticket(day, at(day, 8) + dt.timedelta(seconds=180 * k), known=r.random() < 0.93, channel="phone")
            ticket_1126.append(tid)
        for k in range(10):
            tid, cust = w.ticket(day, at(day, 9) + dt.timedelta(seconds=900 * k), known=r.random() < 0.5, channel="email")
            ticket_1126.append(tid)
    else:
        for k in range(r.randrange(6, 17)):
            w.ticket(day, at(day, 9) + dt.timedelta(seconds=1800 * k))
    for j, (tid, status) in enumerate(w.ticket_followups.pop(day, [])):
        w.ticket_update(tid, status, at(day, 9, 30) + dt.timedelta(seconds=20 * j))
    for k in range(r.choice([1, 1, 2, 2, 2, 3])):
        w.contract(day, at(day, 10, k))
    for j, (cid, kind) in enumerate(sorted(w.contract_events.pop(day, []))):
        w.contract_event(cid, kind, day, at(day, 10, 30) + dt.timedelta(seconds=10 * j))
    if day in plan["scrub"]:
        cand = sorted(c for c, k in w.contracts.items() if k["status"] == "active" and not k["scrubbed"] and c not in scrubbed)
        cid = cand[r.randrange(len(cand))]
        w.scrub(cid, at(day, 11))
        scrubbed.append(cid)
        if len(scrub_purge) < 4 and len(scrubbed) % 2 == 1:
            scrub_purge.append(cid)
            w.schedule(cid, day + dt.timedelta(days=20), "expire")
    if day in scrub_purge_days:
        w.purge(scrub_purge[scrub_purge_days.index(day)], at(day, 11, 30))
    if day in plan["contract_purge"]:
        cand = sorted(c for c, k in w.contracts.items()
                      if k["status"] == "expired" and not k["purged"] and not k["scrubbed"])
        w.purge(cand[r.randrange(len(cand))], at(day, 11, 40))
    for k in range(r.choice([1, 2, 3, 4])):
        w.reprice(at(day, 9, 5, k))
    if r.random() < 0.3:
        w.product_stock(at(day, 9, 10))
    if r.random() < 0.08:
        w.new_product(at(day, 9, 15))
    if r.random() < 0.5:
        w.new_override(day, at(day, 11, 15))
    for k in range(r.randrange(0, 4)):
        aid = w.addresses[r.randrange(len(w.addresses))]
        w.tx(("UPDATE app.addresses SET line2 = %s, updated_at = %s WHERE id = %s", (f"Unit {r.randrange(1, 40)}", at(day, 12, k), aid)))
    if day in plan["address_delete"]:
        aid = w.addresses.pop(r.randrange(len(w.addresses)))
        w.deleted["addresses"].append(aid)
        w.tx(("DELETE FROM app.addresses WHERE id = %s", (aid,)))
    if w.settled and r.random() < 0.9:
        pid = w.settled[r.randrange(len(w.settled))]
        rid = w.next_id("refund")
        w.refunds.append(rid)
        w.tx(("INSERT INTO app.refunds SELECT %s, id, round(amount * %s::numeric, 2), %s, 'completed', %s, %s FROM app.payments WHERE id = %s",
              (rid, r.choice(['0.1', '0.25', '0.5', '1.0']), r.choice(["damaged", "late", "wrong item", "goodwill"]),
               at(day, 14), at(day, 14), pid)))
    if day in plan["refund_delete"]:
        rid = w.refunds.pop(r.randrange(len(w.refunds)))
        w.deleted["refunds"].append(rid)
        w.tx(("DELETE FROM app.refunds WHERE id = %s", (rid,)))
    if day in plan["invoice_delete"] and w.drafts:
        iid = w.drafts.pop(r.randrange(len(w.drafts)))
        lines = [x[0] for x in conn.execute("SELECT id FROM app.invoice_lines WHERE invoice_id = %s ORDER BY id", (iid,)).fetchall()]
        w.deleted["invoices"].append(iid)
        w.deleted["invoice_lines"].extend(lines)
        w.tx(("DELETE FROM app.invoice_lines WHERE invoice_id = %s", (iid,)), ("DELETE FROM app.invoices WHERE id = %s", (iid,)))
    if day in plan["payment_purge"] and w.failed:
        pid = w.failed.pop(0)
        w.deleted["payments"].append(pid)
        w.tx(("DELETE FROM app.payments WHERE id = %s", (pid,)))
    if day <= BLACK_FRIDAY:
        dr.run(at(day, 22), "sync-once")
        drained(conn, "cdcbridge_dr")
    for j, pid in enumerate(w.to_settle.pop(day, [])):
        if pid in st.drill.get("held", []):
            continue
        w.settle(pid, at(day, 23) + dt.timedelta(seconds=2 * j))
    main.run(at(day, 23, 59), "sync-once")
    drained(conn, "cdcbridge_main")
    if day.weekday() == 6:
        conn.execute("SELECT count(*) FROM pg_logical_slot_get_changes('ledger_audit', NULL, NULL)")
    if i % 60 == 0:
        log(f"{day}: {w.txns} shop transactions so far; main driver {main.seconds:.0f}s, dr {dr.seconds:.0f}s")

    return False


def legacy_import():
    """The previous billing system's 2023, imported once in 2024-03 (never in shop)."""
    r = random.Random(2023)
    inv, lines, pays = [], [], []
    lid = 0
    for iid in range(1, 2413):
        issued = dt.datetime(2023, 1, 1, 9, tzinfo=dt.timezone.utc) + dt.timedelta(minutes=int(iid * 217.9))
        n = 3 if iid <= 718 else 4 if iid <= 718 + 0 else (3 if iid % 3 else 4)
        amounts = []
        for k in range(n):
            lid += 1
            if lid > 7930:
                break
            a = money(r.randrange(500, 40000) / 100)
            amounts.append(a)
            lines.append((lid, iid, k + 1, f"LEG-{r.randrange(1, 500):04d}", "imported line", 1, a, a))
        sub = sum(amounts) if amounts else money(r.randrange(500, 9000) / 100)
        tax = money(sub * money(0.2))
        inv.append((iid, 9000 + iid % 700, None, f"L23-{iid:05d}", "GBP", sub + tax, tax, 1, "paid", issued,
                    (issued + dt.timedelta(days=30)).date(), None, issued))
        if iid <= 2377:
            pays.append((iid, iid, "card", sub + tax, "settled", issued, issued, issued + dt.timedelta(days=2), None, issued))
    while lid < 7930:
        lid += 1
        a = money(r.randrange(500, 9000) / 100)
        lines.append((lid, 2412, 100 + lid, "LEG-0000", "imported line", 1, a, a))
    sync = "2024-03-01 02:00:00+00"

    def load(c):
        import csv
        for table, rows in (("invoices", inv), ("invoice_lines", lines), ("payments", pays)):
            path = f"/tmp/legacy_{table}.csv"
            with open(path, "w", newline="") as f:
                csv.writer(f).writerows([["" if v is None else v for v in row] for row in rows])
            cols = [r[0] for r in c.execute(f"SELECT column_name FROM information_schema.columns WHERE table_schema = 'raw' "
                                             f"AND table_name = '{table}' ORDER BY ordinal_position").fetchall()]
            data = cols[:len(rows[0])]
            c.execute(f"INSERT INTO raw.{table} ({', '.join(data)}, _cdc_synced_at) SELECT *, TIMESTAMPTZ '{sync}' FROM "
                      f"read_csv('{path}', header = false, all_varchar = true, nullstr = '')")
            os.remove(path)
    duck(load)


def shop_ddl(w, day):
    """2026-11-24: invoices gain payment terms and a billing contact; support tickets move the
    requester's phone to contact_phone (E.164), expand then contract."""
    w.tx(("ALTER TABLE app.invoices ADD COLUMN payment_terms_days int NOT NULL DEFAULT 30", None),
         ("ALTER TABLE app.invoices ADD COLUMN billing_contact_email text", None))
    w.tx(("ALTER TABLE app.support_tickets ADD COLUMN contact_phone text", None))
    rows = w.c.execute("SELECT id, requester_phone FROM app.support_tickets WHERE requester_phone IS NOT NULL ORDER BY id").fetchall()
    w.tx(*[("UPDATE app.support_tickets SET contact_phone = %s WHERE id = %s", (e164(p), tid)) for tid, p in rows])
    w.tx(("ALTER TABLE app.support_tickets DROP COLUMN requester_phone", None))
    w.ddl_done = True
    log(f"2026-11-24: shop schema change; {len(rows)} ticket phones copied to contact_phone")


sys.path.insert(0, "/gen/late")


if __name__ == "__main__":
    phase = sys.argv[1] if len(sys.argv) > 1 else "all"
    if phase in ("history", "all"):
        pg = Postgres()
        st, main_d, dr_d = setup(pg)
        conn = st.w.c
        run(pg, st, main_d, dr_d, conn, HISTORY_END)
        checkpoint(pg, st, main_d, dr_d, conn)
    if phase in ("late", "all"):
        from late import finish
        pg, st, main_d, dr_d, conn = resume()
        run(pg, st, main_d, dr_d, conn, END)
        main_d.close()
        dr_d.close()
        log(f"history done at {END} 06:00: {st.w.txns} shop transactions")
        conn.close()
        finish(pg, st)
