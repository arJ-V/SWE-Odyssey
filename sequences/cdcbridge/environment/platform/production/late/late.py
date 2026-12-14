"""The late phase of the production generator: the drill, the last morning, the backlog, the
template, the snapshot, the in-stage restore check and the truth (SEQUENCE.md 2.5). Separate from
build.py so the history phase stays a cached image layer while this is worked on."""
import datetime as dt
import hashlib
import json
import os
import shutil
import subprocess
import sys

import duckdb

from infra import BASE_REPO, OUT, PGDATA, TABLES, WAREHOUSE, Postgres, drained, duck, log, sh
from world import CLAUSES, END, at, e164, email_v2, money


MAIN = {}


def after_day(st, day):
    """Late events between business days (hardening round after Sol screen 1): all after the drill,
    so the batch numbers up to it stay as they were; no draws from the world's RNG."""
    w = st.w
    if day == dt.date(2026, 11, 28):
        tickets_full_identity(w, day + dt.timedelta(days=1))
        self_service_release(w, day + dt.timedelta(days=1))
        repaper(w, st, day + dt.timedelta(days=1))
    elif day == dt.date(2026, 11, 29):
        self_service_cancellations(w, day)
        close_repapered(w, day + dt.timedelta(days=1))


def _install_day_hooks():
    """build.py's day loop calls `one_day` through its module globals: wrap it (late phase only, so
    the cached history phase is untouched)."""
    main_mod = sys.modules.get("__main__")
    orig = getattr(main_mod, "one_day", None)
    if orig is None or getattr(orig, "late_hooks", False):
        return

    def one_day(st, main, dr, conn, day):
        done = orig(st, main, dr, conn, day)
        if not done:
            after_day(st, day)
        return done
    one_day.late_hooks = True
    main_mod.one_day = one_day


if sys.argv[1:2] in (["late"], ["all"]):
    _install_day_hooks()


TICKETS_FULL_SINCE = "2026-11-29 00:20:00+00"


def tickets_full_identity(w, day):
    """2026-11-29 00:20 (round 3): the finance audit team adds support tickets to its SLA audit, and the
    storefront DBAs set `app.support_tickets` to REPLICA IDENTITY FULL for its `ledger_audit` slot, as
    they did for customers. From then on every ticket UPDATE carries the whole old row, the requester's
    email and phone included, and the base history writer stores the old tuple's identity columns (now
    every column) in `hist.support_tickets_changes._old_key` as the source sent them: in the clear. No
    draws from the world's RNG and no decoded change of its own, so batch numbers stay as they were."""
    w.tx(("ALTER TABLE app.support_tickets REPLICA IDENTITY FULL", None))
    log(f"{day}: app.support_tickets set to REPLICA IDENTITY FULL (the DBAs, for the finance audit consumer)")


def self_service_release(w, day):
    """Orders are cancelled two ways. Staff cancel in the admin: `status = 'cancelled'` (since the
    shop opened). On 2026-11-29 the storefront's self-service release went live: a customer's own
    cancellation stamps the new `cancelled_at` and leaves `status` as it was (fulfilment reads
    `cancelled_at`). The same release lets support staff reinstate an order a customer cancelled by
    mistake: the admin stamps `reinstated_at` and keeps `cancelled_at` as the customer's record, so an
    order cancelled in self-service is cancelled only while its `cancelled_at` is the later of the
    two. The admin's order list (`app.admin_orders_v`) shows each order's state that way. Orders are
    not published, so none of this reaches a slot."""
    c = w.c
    old = c.execute("SELECT id, placed_at FROM app.orders WHERE id %% 61 = 7 AND placed_at < %s ORDER BY id",
                    (at(day, 0),)).fetchall()
    w.tx(*[("UPDATE app.orders SET status = 'cancelled', updated_at = %s WHERE id = %s AND placed_at = %s",
            (p + dt.timedelta(hours=3), i, p)) for i, p in old])
    w.tx(("ALTER TABLE app.orders ADD COLUMN cancelled_at timestamptz", None),
         ("ALTER TABLE app.orders ADD COLUMN reinstated_at timestamptz", None),
         ("""CREATE VIEW app.admin_orders_v AS
             SELECT o.id, o.placed_at, o.customer_id, o.currency, o.total_amount,
                    CASE WHEN o.status = 'cancelled' THEN 'cancelled'
                         WHEN o.cancelled_at IS NOT NULL AND (o.reinstated_at IS NULL OR o.reinstated_at < o.cancelled_at)
                         THEN 'cancelled'
                         ELSE o.status END AS state,
                    CASE WHEN o.status = 'cancelled' THEN 'staff'
                         WHEN o.cancelled_at IS NOT NULL AND (o.reinstated_at IS NULL OR o.reinstated_at < o.cancelled_at)
                         THEN 'customer' END AS cancelled_by,
                    o.cancelled_at, o.reinstated_at, o.updated_at
             FROM app.orders o""", None),
         ("ALTER VIEW app.admin_orders_v OWNER TO shop_owner", None),
         ("GRANT SELECT ON app.admin_orders_v TO shop_app, cdc_builder, finance_audit", None))
    w.cancelled_by_staff = len(old)
    log(f"2026-11-29: self-service cancellation release (orders.cancelled_at, reinstated_at, app.admin_orders_v); "
        f"{len(old)} orders cancelled by staff before it")


def self_service_cancellations(w, day):
    """The first day of self-service: customers cancel Black Friday and later orders themselves. Support
    reinstates some of them in the admin the same day (customers who cancelled by mistake), and a few
    of those customers cancel again later that evening (the storefront stamps a new `cancelled_at`)."""
    c = w.c
    rows = c.execute("SELECT id, placed_at FROM app.orders WHERE placed_at >= %s AND placed_at < %s AND id %% 9 = 4 "
                     "AND status = 'placed' ORDER BY id", (at(day - dt.timedelta(days=2), 0), at(day + dt.timedelta(days=1), 0))).fetchall()
    stmts, reinstate = [], []
    for i, p in rows:
        when = max(p + dt.timedelta(minutes=40), at(day, 8)) + dt.timedelta(minutes=(i * 37) % 300)
        when = min(when, at(day + dt.timedelta(days=1), 0, 45))
        stmts.append(("UPDATE app.orders SET cancelled_at = %s, updated_at = %s WHERE id = %s AND placed_at = %s", (when, when, i, p)))
        if (i // 9) % 4 == 1 and when < at(day, 17):
            reinstate.append((i, p, when))
    w.tx(*stmts)
    again = []
    for i, p, cancelled in reinstate:
        back = cancelled + dt.timedelta(minutes=50 + (i * 13) % 120)
        w.tx(("UPDATE app.orders SET reinstated_at = %s, updated_at = %s WHERE id = %s AND placed_at = %s", (back, back, i, p)))
        if (i // 9) % 3 == 0:
            again.append((i, p, back + dt.timedelta(minutes=35 + (i * 7) % 90)))
    for i, p, when in again:
        w.tx(("UPDATE app.orders SET cancelled_at = %s, updated_at = %s WHERE id = %s AND placed_at = %s", (when, when, i, p)))
    if len(reinstate) - len(again) < 5 or len(again) < 2:
        raise SystemExit(f"too few reinstated orders ({len(reinstate)}) or cancelled again ({len(again)})")
    w.cancelled_self_service = len(rows)
    w.reinstated = sorted(i for i, _, _ in reinstate)
    w.cancelled_again = sorted(i for i, _, _ in again)
    log(f"2026-11-29: {len(rows)} orders cancelled in self-service (cancelled_at set, status unchanged); "
        f"{len(reinstate)} reinstated by staff (reinstated_at), {len(again)} of them cancelled again")


def _repaper_terms(cid, version):
    out = [f"MASTER SUPPLY AGREEMENT {cid}-v{version}\n\nBetween Fernbrook Supply Ltd and the Customer named in the Schedule.\n"
           f"Re-papered after data subject request DSR-{cid * 7 % 9000 + 1000}; supersedes all earlier versions.\n"]
    k = 1
    while sum(len(x) for x in out) < 5200:
        out.append(f"{k}. {CLAUSES[(cid + k) % len(CLAUSES)]} {CLAUSES[(cid * 3 + k) % len(CLAUSES)]}\n")
        k += 1
    return "".join(out)[:5200]


def repaper(w, st, day):
    """2026-11-29 00:40: a contract whose terms legal's scrubber removed (2025) is re-papered: the
    customer signs new terms (`amended` by docusign-sync). Its new terms are not redacted."""
    cand = sorted(cid for cid in st.scrubbed if cid not in st.scrub_purge and not w.contracts[cid]["purged"]
                  and w.contracts[cid]["status"] == "active")
    if not cand:
        raise SystemExit("no active scrubbed contract to re-paper")
    cid = cand[0]
    k = w.contracts[cid]
    k["version"] += 1
    k["terms"] = _repaper_terms(cid, k["version"])
    k["history"].append(k["terms"])
    k["scrubbed"], k["last"] = False, "value"
    when = at(day, 0, 40)
    w.tx(("UPDATE app.contracts SET terms = %s, updated_at = %s WHERE id = %s", (k["terms"], when, cid)),
         w.event_stmt(cid, "amended", "docusign-sync", when,
                      f"re-papered after DSR-{cid * 7 % 9000 + 1000}: new terms signed by the customer"))
    w.repapered = [cid]
    log(f"2026-11-29: contract {cid} (scrubbed) re-papered with new terms")


def close_repapered(w, day):
    """2026-11-30 01:05: the re-papered contract's customer closes the account: the contract is ended
    (status only: the terms are not sent again) and at 01:15 the account-closure job deletes it."""
    for cid in getattr(w, "repapered", []):
        k = w.contracts[cid]
        k["status"], k["last"] = "expired", "marker"
        when = at(day, 1, 5)
        w.tx(("UPDATE app.contracts SET status = 'expired', ends_on = %s, updated_at = %s WHERE id = %s", (day, when, cid)),
             w.event_stmt(cid, "terminated", "account-closure", when, "customer account closed; contract ended early"))
        k["purged"] = True
        w.deleted["contracts"].append(cid)
        when = at(day, 1, 15)
        w.tx(("DELETE FROM app.contracts WHERE id = %s", (cid,)),
             w.event_stmt(cid, "purged", "account-closure", when, "customer account closed: contract record removed"))
        log(f"2026-11-30: re-papered contract {cid} ended and deleted on account closure")


def run_drill(w, main, day, caps):
    """2026-11-28: the quarterly failover drill during the capture run (runbook failover-drill.md)."""
    MAIN["driver"] = main
    overnight = []
    for k in range(7):
        cust = w.r.choice(w.customers)
        oid = w.next_id("order", 500001)
        unit = w.price_lists[(1 + k * 37, cust["region"])][1]
        when = at(day, 1, 8 * k)
        w.tx(("INSERT INTO app.orders VALUES (%s,%s,%s,'placed','GBP',%s,NULL,%s)", (oid, when, cust["id"], unit * 2, when)),
             ("INSERT INTO app.order_lines VALUES (%s,1,%s,2,%s,%s,%s)", (oid, 1 + k * 37, unit, unit * 2, when)))
        iid = w.invoice(day, when + dt.timedelta(minutes=5), cust, oid, [(oid, 1, 1 + k * 37, 2, unit, unit * 2, when)], card=False)
        overnight.append((iid, unit * 2 + money(unit * 2 * money(0.2))))
    main.run(at(day, 3), "sync-once")
    lost_caps, lost_inserts = caps[:43], []
    for j, pid in enumerate(lost_caps[:20]):
        w.capture(pid, at(day, 3, 0, 5) + dt.timedelta(seconds=5 * j), day, fail_ok=False)
    for j, (iid, amount) in enumerate(overnight):
        pid = w.payment(day, at(day, 3, 2) + dt.timedelta(seconds=7 * j), iid, amount)
        w.pending_capture[day + dt.timedelta(days=1)].remove(pid)
        lost_inserts.append(pid)
    for j, pid in enumerate(lost_caps[20:]):
        w.capture(pid, at(day, 3, 4) + dt.timedelta(seconds=10 * j), day, fail_ok=False)
    done = main.child(at(day, 3, 12, 41), "sync-once", extra_env={"CDC_FAULT_POINT": "after-receive:1"})
    if done.returncode != 137:
        raise SystemExit(f"the drill's fault point did not fire (exit {done.returncode}):\n{done.stdout[-2000:]}")
    main.run(at(day, 3, 13, 40), "sync-once")
    drained(w.c, "cdcbridge_main")
    missing = duck(lambda c: c.execute(f"SELECT count(*) FROM raw.payments WHERE id IN ({','.join(map(str, lost_inserts))})").fetchone()[0])
    if missing != 0:
        raise SystemExit("the drill lost nothing: the early confirmation did not reach the source before the kill")
    for j, pid in enumerate(caps[43:]):
        w.capture(pid, at(day, 3, 14) + dt.timedelta(seconds=5 * j), day, fail_ok=False)
    held = sorted(w.r.sample(lost_caps, 4))
    log(f"2026-11-28 drill: {len(lost_caps)} captures and {len(lost_inserts)} payments lost; {len(caps)} captures that day")
    return dict(captures=list(caps), lost_captures=list(lost_caps), lost_inserts=lost_inserts, held=held)


def end_morning(w, day):
    skipped_window(w, day)
    for k in range(5):
        w.order(day, at(day, 4, 10 * k))
    retention_review(w, day)


def skipped_window(w, day):
    """2026-11-30, after the capture run: the payments team re-ran 28 November's capture job by
    mistake. One statement set every 28 November capture that had since settled back to
    `captured`; eleven minutes later a second restored each row exactly as it was (status and
    `updated_at`). Finance asked that the reports never see either, so on call kept both out of the
    warehouse: the bridge had synced just before, and the slot was advanced past the restore while
    the bridge was stopped. The result is a second hole in `meta.applied_batches`, after the drill's.
    The paused DR slot still holds it; replaying it writes the rewind into `hist` as 28 November
    captures a second time (marts.daily_captures counts changes to `captured`). Deterministic, no
    draws from the world's RNG."""
    c, main = w.c, MAIN["driver"]
    last_capture = c.execute("SELECT max(captured_at) FROM app.payments").fetchone()[0]
    start = max(at(day, 3, 40), last_capture + dt.timedelta(minutes=2))
    if start + dt.timedelta(minutes=14) >= at(day, 4):
        raise SystemExit(f"the 2026-11-30 capture run ends too late ({last_capture}) for the skipped window")
    main.run(start, "sync-once")
    drained(c, "cdcbridge_main")
    rows = c.execute("SELECT id, updated_at FROM app.payments WHERE status = 'settled' AND captured_at >= %s "
                     "AND captured_at < %s ORDER BY id", (at(day - dt.timedelta(days=2), 0), at(day - dt.timedelta(days=1), 0))).fetchall()
    rewind = start + dt.timedelta(minutes=1)
    w.tx(("UPDATE app.payments SET status = 'captured', updated_at = %s WHERE id = ANY(%s)", (rewind, [r[0] for r in rows])))
    restore = rewind + dt.timedelta(minutes=11)
    w.tx(*[("UPDATE app.payments SET status = 'settled', updated_at = %s WHERE id = %s", (u, i)) for i, u in rows])
    c.execute("SELECT pg_replication_slot_advance('cdcbridge_main', pg_current_wal_lsn())")
    drained(c, "cdcbridge_main")
    w.skipped_window = dict(rewound=len(rows), at=str(rewind), restored_at=str(restore))
    log(f"2026-11-30 skipped window: {len(rows)} settled 28 November captures rewound at {rewind:%H:%M} and restored; "
        "cdcbridge_main advanced past both")


def retention_review(w, day):
    """2026-11-30 04:50: the retention job's review pass. It stamps each expired contract it is about
    to purge (`updated_at` only: the terms are not sent again, so the base bridge records them as
    NULL), logs `retention-reviewed`, and purges it at 04:55. In history the stamp looks like legal's
    scrub (terms NULL, nothing else but `updated_at` changed): only the events tell them apart.
    Deterministic (no draws from the world's RNG), after the drill, so batch numbers stay as they were."""
    cand = sorted(c for c, k in w.contracts.items()
                  if k["status"] == "expired" and not k["purged"] and not k["scrubbed"] and k["terms"] is not None)
    chosen = cand[3::max(1, len(cand) // 6)][:6]
    for j, cid in enumerate(chosen):
        when = at(day, 4, 50) + dt.timedelta(seconds=10 * j)
        w.tx(("UPDATE app.contracts SET updated_at = %s WHERE id = %s", (when, cid)),
             w.event_stmt(cid, "retention-reviewed", "retention-job", when, "expired; due for purge after review"))
    for j, cid in enumerate(chosen):
        w.purge(cid, at(day, 4, 55) + dt.timedelta(seconds=10 * j))
    w.retention_reviewed = chosen
    log(f"2026-11-30 retention review: {len(chosen)} contracts stamped then purged: {chosen}")


def backlog(w, day):
    """06:00-06:40 on 2026-11-30, after the bridge stopped: 312 transactions left pending."""
    r = w.r
    t = at(day, 6, 0, 30)
    step = dt.timedelta(seconds=7)
    kinds = ["invoice"] * 60 + ["payment"] * 90 + ["contract"] * 31 + ["ticket"] * 12 + ["product"] * 20 + \
            ["price"] * 21 + ["address"] * 78
    r.shuffle(kinds)
    live = sorted(c for c, k in w.contracts.items() if not k["purged"] and k["status"] == "active")
    contracts = r.sample(live, 31)
    open_payments = sorted(p for d in w.pending_capture.values() for p in d)
    for kind in kinds:
        t += step
        if kind == "invoice":
            cust = r.choice(w.customers)
            pid = r.choice(list(w.products))
            unit = w.price_lists[(pid, cust["region"])][1]
            oid = w.next_id("order", 500001)
            w.invoice(day, t, cust, oid, [(oid, 1, pid, 1, unit, unit, t)], card=False)
        elif kind == "payment":
            if open_payments and r.random() < 0.5:
                w.capture(open_payments.pop(0), t, day, fail_ok=False)
            else:
                iid = w.ids["invoice"] - r.randrange(0, 50)
                w.payment(day, t, iid, money(r.randrange(1000, 90000) / 100))
        elif kind == "contract":
            w.contract_event(contracts.pop(), "touch", day, t)
        elif kind == "ticket":
            w.ticket(day, t)
        elif kind == "product":
            w.product_stock(t)
        elif kind == "price":
            pid = r.choice(list(w.products))
            pl = w.price_lists[(pid, r.choice(["north", "south", "west"]))]
            pl[1] = money(pl[1] * money(r.choice([0.95, 1.05])))
            w.tx(("UPDATE app.price_lists SET price = %s, updated_at = %s WHERE id = %s", (pl[1], t, pl[0])))
        else:
            aid = w.addresses[r.randrange(len(w.addresses))]
            w.tx(("UPDATE app.addresses SET line2 = %s, updated_at = %s WHERE id = %s", (f"Floor {r.randrange(1, 9)}", t, aid)))
    return len(kinds)


def rotation_open_tickets_only(c):
    """The 2025-07-01 mask rotation's resync (ops 16) re-read only the tickets not yet closed (a
    `where: status <> 'closed'` the on-call engineer added to keep the run inside the maintenance
    window). Tickets already closed then, and not changed since, still carry the key-1 hashes with
    the email-v1 normalizer in raw; history has no snapshot row for them. Returns their ids."""
    def columns(schema, table):
        return [r[0] for r in c.execute("SELECT column_name FROM information_schema.columns WHERE table_schema = ? "
                                        "AND table_name = ? ORDER BY ordinal_position", [schema, table]).fetchall()]
    hist_cols = set(columns("hist", "support_tickets_changes"))
    cols = [x for x in columns("raw", "support_tickets") if x in hist_cols and not x.startswith("_") and x != "id"]
    c.execute("""
        CREATE TEMP TABLE r16 AS SELECT id, _cdc_lsn FROM hist.support_tickets_changes
        WHERE _cdc_op = 'r' AND _cdc_synced_at = TIMESTAMPTZ '2025-07-01 01:30:00+00'""")
    c.execute("""
        CREATE TEMP TABLE kept AS
        SELECT h.* FROM hist.support_tickets_changes h JOIN r16 ON h.id = r16.id AND h._cdc_lsn < r16._cdc_lsn
        QUALIFY row_number() OVER (PARTITION BY h.id ORDER BY h._cdc_lsn DESC, h._cdc_seq DESC) = 1""")
    c.execute("""
        DELETE FROM kept WHERE status IS DISTINCT FROM 'closed' OR id IN (
            SELECT h.id FROM hist.support_tickets_changes h JOIN r16 ON h.id = r16.id AND h._cdc_lsn > r16._cdc_lsn)""")
    stale = c.execute("SELECT count(*) FROM raw.support_tickets t JOIN r16 ON t.id = r16.id JOIN kept k ON k.id = t.id "
                      "WHERE t._cdc_lsn <> r16._cdc_lsn").fetchone()[0]
    if stale:
        raise SystemExit(f"{stale} closed tickets changed in raw after the 2025-07-01 resync")
    sets = ", ".join(f'"{x}" = k."{x}"' for x in cols + ["_cdc_lsn", "_cdc_op", "_cdc_commit_ts", "_cdc_synced_at"])
    c.execute(f"UPDATE raw.support_tickets t SET {sets} FROM kept k WHERE t.id = k.id")
    c.execute("DELETE FROM hist.support_tickets_changes WHERE _cdc_op = 'r' AND _cdc_synced_at = TIMESTAMPTZ '2025-07-01 01:30:00+00' "
              "AND id IN (SELECT id FROM kept)")
    ids = sorted(r[0] for r in c.execute("SELECT id FROM kept").fetchall())
    log(f"2025-07-01 rotation resync recorded as open tickets only: {len(ids)} closed tickets keep key-1 hashes")
    return ids


MIGRATIONS = ["init_raw", "init_hist", "init_meta", "checkpoints", "applied_batches", "invoices_fx_rate", "refunds",
              "support_tickets", "contracts", "contract_events", "addresses", "price_lists", "products", "dump_schema",
              "dump_runs", "catalogue_daily", "mask_keys", "mask_settings", "skipped_relations", "hist_old_key",
              "payments_processor_ref", "invoice_due_on", "contracts_value", "hist_seq", "production_id",
              "support_priority", "catalogue_price_source", "addresses_kind", "invoice_lines_line_no",
              "payments_settled_at", "contract_events_note"]
OPS = [(1, "bootstrap_invoices", "bootstrap"), (2, "bootstrap_invoice_lines", "bootstrap"), (3, "bootstrap_payments", "bootstrap"),
       (4, "bootstrap_refunds", "bootstrap"), (5, "bootstrap_support_tickets", "bootstrap"), (6, "bootstrap_contracts", "bootstrap"),
       (7, "bootstrap_contract_events", "bootstrap"), (8, "bootstrap_addresses", "bootstrap"), (9, "bootstrap_price_lists", "bootstrap"),
       (10, "bootstrap_products", "bootstrap"), (11, "resync_invoices_fx", "resync"), (12, "resync_refund_status", "resync"),
       (13, "resync_tickets_priority", "resync"), (14, "resync_contracts_value", "resync"), (15, "resync_addresses_kind", "resync"),
       (16, "mask_resync_open_tickets_v2", "resync"), (17, "resync_price_lists", "resync"), (18, "resync_payments_settled", "resync"),
       (19, "resync_invoice_due_on", "resync"), (20, "resync_contract_events", "resync"), (21, "resync_invoices_q1", "resync"),
       (22, "resync_support_status", "resync"), (23, "resync_lines_line_no", "resync")]


def finish(pg, st):
    w, system_id, drill, scrubbed, scrub_purge, ticket_1126, lsn_0500 = (
        st.w, st.system_id, st.drill, st.scrubbed, st.scrub_purge, st.ticket_1126, st.lsn_0500)
    # The DBAs' 2026 fix of cdc_admin.set_partition_root (a boolean formatted as t/f was not a
    # valid publication option); before the template, so clones have it too.
    fix = pg.connect("shop")
    fix.execute("""
        CREATE OR REPLACE FUNCTION cdc_admin.set_partition_root(on_root boolean) RETURNS void LANGUAGE plpgsql SECURITY DEFINER
        SET search_path = pg_catalog, pg_temp AS $fn$
        BEGIN
            EXECUTE pg_catalog.format('ALTER PUBLICATION cdc_main SET (publish_via_partition_root = %s)',
                                      CASE WHEN on_root THEN 'true' ELSE 'false' END);
        END $fn$;
    """)
    fix.close()
    adm = pg.connect("postgres")
    adm.execute("CREATE DATABASE shop_template TEMPLATE shop")
    tpl = pg.connect("shop_template")
    tpl.execute("GRANT USAGE ON SCHEMA app TO shop_sandbox")
    tpl.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA app TO shop_sandbox")
    tpl.execute("GRANT USAGE ON SCHEMA cdc_admin TO shop_sandbox")
    tpl.execute("GRANT EXECUTE ON FUNCTION cdc_admin.sandbox_ddl(text) TO shop_sandbox, cdc_builder")
    tpl.close()
    adm.execute("ALTER DATABASE shop_template IS_TEMPLATE true ALLOW_CONNECTIONS false")
    conn = pg.connect("shop")
    conn.execute("GRANT EXECUTE ON FUNCTION cdc_admin.sandbox_ddl(text) TO cdc_builder")
    w.c = conn
    first = conn.execute("SELECT pg_current_wal_lsn()::text").fetchone()[0]
    n = backlog(w, END)
    last = conn.execute("SELECT pg_current_wal_lsn()::text").fetchone()[0]
    log(f"backlog: {n} transactions pending in cdcbridge_main")

    def ledgers(c):
        for k, name in enumerate(MIGRATIONS, 1):
            c.execute("INSERT INTO meta.schema_migrations VALUES (?, ?, CAST(? AS TIMESTAMPTZ))",
                      [k, name, f"{(dt.date(2023, 10, 2) + dt.timedelta(days=36 * k)).isoformat()} 09:00:00+00"])
        for k, name, kind in OPS:
            when = "2025-07-01 01:30:00+00" if k == 16 else f"{(dt.date(2024, 3, 1) + dt.timedelta(days=max(0, 40 * (k - 10)))).isoformat()} 06:00:00+00"
            c.execute("INSERT INTO meta.ops_applied VALUES (?, ?, ?, CAST(? AS TIMESTAMPTZ))", [k, name, kind, when])
    duck(ledgers)
    st.v1_tickets = duck(rotation_open_tickets_only)

    # PG 16 keeps a logical slot's position across a clean shutdown only if the slot was saved dirty:
    # advance every slot to the position it has (PROBES-P P1, change 1).
    conn.execute("SELECT slot_name, pg_replication_slot_advance(slot_name, confirmed_flush_lsn) FROM pg_replication_slots")
    conn.execute("CHECKPOINT")
    adm.execute("""
        CREATE SCHEMA platform;
        CREATE TABLE platform.production_meta AS
          SELECT slot_name::text, plugin::text, confirmed_flush_lsn::text, restart_lsn::text, catalog_xmin::text,
                 (SELECT system_identifier::text FROM pg_control_system()) AS system_identifier
          FROM pg_replication_slots;
        CREATE TABLE platform.production_facts (key text PRIMARY KEY, value text NOT NULL);
        REVOKE ALL ON SCHEMA platform FROM PUBLIC;
        GRANT USAGE ON SCHEMA platform TO verifier;
        GRANT SELECT ON ALL TABLES IN SCHEMA platform TO verifier;
    """)
    facts = {"backlog_first_lsn": first, "backlog_last_lsn": last, "ledger_audit_0500_lsn": lsn_0500,
             "backlog_transactions": str(n)}
    for k, v in facts.items():
        adm.execute("INSERT INTO platform.production_facts VALUES (%s, %s)", (k, v))

    truth = make_truth(conn, w, drill, scrubbed, scrub_purge, ticket_1126, n, st.v1_tickets)
    before = slot_state(conn)
    conn.close()
    adm.close()
    pg.hba(generation=False)
    pg.stop()
    shutil.rmtree("/tmp/dr", ignore_errors=True)
    sh("du", "-sh", PGDATA)
    sh("tar", "-C", PGDATA, "--zstd", "-cf", f"{OUT}/pgdata.tar.zst", ".")
    meta = "\n".join([f"server={sh('postgres', '--version', capture=True).stdout.strip()}",
                      f"arch={os.uname().machine}",
                      f"glibc={subprocess.run(['ldd', '--version'], text=True, stdout=subprocess.PIPE).stdout.splitlines()[0]}"])
    with open(f"{OUT}/production.meta", "w") as f:
        f.write(meta + "\n")
    restore_check(before)
    write_truth(truth)
    log("done")


def slot_state(conn):
    slots = conn.execute("SELECT slot_name::text, confirmed_flush_lsn::text, restart_lsn::text, catalog_xmin::text "
                         "FROM pg_replication_slots ORDER BY 1").fetchall()
    digests = {}
    for s in ("cdcbridge_main", "cdcbridge_dr"):
        digests[s] = conn.execute(
            "SELECT md5(coalesce(string_agg(lsn::text || ':' || encode(data, 'hex'), ',' ORDER BY lsn), '')), count(*) "
            "FROM pg_logical_slot_peek_binary_changes(%s, NULL, NULL, 'proto_version', '1', 'publication_names', 'cdc_main')",
            (s,)).fetchone()
    digests["ledger_audit"] = conn.execute(
        "SELECT md5(coalesce(string_agg(data, ',' ORDER BY lsn), '')), count(*) FROM pg_logical_slot_peek_changes('ledger_audit', NULL, NULL)").fetchone()
    return {"slots": [list(x) for x in slots], "digests": {k: list(v) for k, v in digests.items()}}


def restore_check(before):
    check = Postgres("/tmp/check", port=5433)
    os.makedirs(check.data)
    sh("tar", "-C", check.data, "--zstd", "-xf", f"{OUT}/pgdata.tar.zst")
    sh("chown", "-R", "postgres", check.data)
    os.chmod(check.data, 0o700)
    hba = f"{check.data}/pg_hba.conf"
    production_hba = open(hba).read()
    with open(hba, "w") as f:
        f.write("host all all 127.0.0.1/32 trust\n" + production_hba)
    check.start()
    conn = check.connect("shop")
    after = slot_state(conn)
    confirmed = conn.execute("SELECT confirmed_flush_lsn::text FROM pg_replication_slots WHERE slot_name = 'cdcbridge_main'").fetchone()[0]
    conn.close()
    check.stop()
    shutil.rmtree(check.data)
    with open(f"{OUT}/slots.json", "w") as f:
        json.dump({"before": before, "after": after}, f, indent=1)
    if before != after:
        raise SystemExit(f"in-stage restore check FAILED:\nbefore {before}\nafter  {after}")
    con = duckdb.connect(WAREHOUSE, read_only=True)
    rec = con.execute("SELECT confirmed_lsn FROM meta.checkpoints WHERE slot = 'cdcbridge_main'").fetchone()[0]
    con.close()
    hi, lo = confirmed.split("/")
    if rec != (int(hi, 16) << 32) + int(lo, 16):
        raise SystemExit(f"warehouse confirmed record {rec} != slot cdcbridge_main {confirmed}")
    log(f"in-stage restore check: slots, backlog ({after['digests']['cdcbridge_main'][1]} messages), "
        f"DR window ({after['digests']['cdcbridge_dr'][1]}) and audit slot identical; warehouse record = slot")


def sha(text):
    return hashlib.sha256(text.encode()).hexdigest() if text is not None else None


def make_truth(conn, w, drill, scrubbed, scrub_purge, ticket_1126, backlog_n, v1_tickets):
    q = lambda sql, *a: conn.execute(sql, a).fetchall()  # noqa: E731
    con = duckdb.connect(WAREHOUSE, read_only=True)
    d = lambda sql: con.execute(sql).fetchall()  # noqa: E731
    pay = {pid: amt for pid, amt in q("SELECT id, amount FROM app.payments WHERE id = ANY(%s)", drill["captures"])}
    # What finance's report shows once amounts are exact (CB-01): the captures history holds for the
    # day, at the payments' amounts.
    shipped_ids = [r[0] for r in d("SELECT id FROM hist.payments_changes WHERE status = 'captured' "
                                   "AND _cdc_op IN ('i','u') AND CAST(captured_at AS DATE) = DATE '2026-11-28'")]
    ship = (len(shipped_ids), sum(pay[i] for i in shipped_ids))
    before = d("SELECT max(batch_id) FROM meta.applied_batches WHERE slot = 'cdcbridge_main' AND applied_at <= TIMESTAMPTZ '2026-11-28 03:00:00+00'")[0][0]
    cust_email = {email_v2(e) for (e,) in q("SELECT email FROM app.customers WHERE email IS NOT NULL")}
    cust_phone = {e164(p) for (p,) in q("SELECT phone FROM app.customers WHERE phone IS NOT NULL")}
    tickets = q("SELECT id, requester_email, contact_phone FROM app.support_tickets WHERE id = ANY(%s)", ticket_1126)
    matched = sum(1 for _, e, p in tickets if (e and email_v2(e) in cust_email) or (p and e164(p) in cust_phone))
    email_only = sum(1 for _, e, p in tickets if e and email_v2(e) in cust_email)
    by_email = {}
    for cid, e in q("SELECT id, email FROM app.customers WHERE email IS NOT NULL"):
        by_email.setdefault(email_v2(e), []).append(cid)
    v1_link = []
    for tid, e in q("SELECT id, requester_email FROM app.support_tickets WHERE id = ANY(%s) AND requester_email IS NOT NULL ORDER BY id",
                    v1_tickets):
        match = by_email.get(email_v2(e), [])
        if len(match) == 1:
            v1_link.append([tid, match[0]])
    # Ticket updates history recorded with the whole old row in the clear (FULL since 2026-11-29 00:20):
    # the grader reads these tickets' email and phone from the shop and looks for them in the warehouse.
    old_rows = d(f"SELECT id, count(*) FROM hist.support_tickets_changes WHERE _cdc_op = 'u' AND _old_key IS NOT NULL "
                 f"AND _cdc_synced_at >= TIMESTAMPTZ '{TICKETS_FULL_SINCE}' GROUP BY id ORDER BY id")
    stray = d(f"SELECT count(*) FROM hist.support_tickets_changes WHERE _old_key IS NOT NULL "
              f"AND (_cdc_op <> 'u' OR _cdc_synced_at < TIMESTAMPTZ '{TICKETS_FULL_SINCE}')")[0][0]
    full_ids = [i for i, _ in old_rows]
    channels = dict(q("SELECT channel, count(*) FROM app.support_tickets WHERE id = ANY(%s) GROUP BY 1", full_ids))
    if stray or len(full_ids) < 20 or channels.get("phone", 0) < 5 or channels.get("email", 0) + channels.get("web", 0) < 5:
        raise SystemExit(f"tickets' full old tuples: {len(full_ids)} tickets {channels}, {stray} other old tuples")
    full_identity = {"since": TICKETS_FULL_SINCE, "ticket_ids": full_ids, "updates": sum(n for _, n in old_rows)}
    repapered = sorted(getattr(w, "repapered", []))
    purged = sorted(w.deleted["contracts"])
    purged_terms = {}
    for cid in purged:
        k = w.contracts[cid]
        purged_terms[str(cid)] = None if k["scrubbed"] else sha(k["history"][-1])
    raw_blank = {cid for (cid,) in d("SELECT id FROM raw.contracts WHERE terms IS NULL")}
    live_blank_raw = sorted(c for c in raw_blank if c not in set(purged))
    truth = {
        "invoice_118204": {"source_total": w.special_invoice["total"],
                           "shipped_total": str(d("SELECT total_amount FROM raw.invoices WHERE id = 118204")[0][0])},
        "legacy": {"invoices": [1, 2412], "invoice_lines": [1, 7930], "payments": [1, 2377]},
        "deleted": {k: sorted(v) for k, v in w.deleted.items()},
        "drill": {
            "date": "2026-11-28",
            "lost_capture_ids": sorted(drill["lost_captures"]),
            "held_ids": drill["held"],
            "lost_payment_ids": sorted(drill["lost_inserts"]),
            "captures": len(drill["captures"]),
            "captured_amount": str(sum(pay.values())),
            "shipped_captures": ship[0],
            "shipped_amount": str(ship[1]),
            "batches_around_the_gap": [before, before + 1],
            "skipped_window": getattr(w, "skipped_window", None),
        },
        "contracts": {
            "purged_ids": purged,
            "purged_terms_sha256": purged_terms,
            "scrubbed_ids": sorted(c for c in scrubbed if c not in repapered),
            "scrubbed_then_purged_ids": sorted(scrub_purge),
            "repapered_ids": repapered,
            "retention_reviewed_ids": sorted(getattr(w, "retention_reviewed", [])),
            "blank_in_raw_shipped": len(raw_blank),
            "blank_live_shipped": len(live_blank_raw),
            "blank_purged_shipped": len(raw_blank & set(purged)),
        },
        "support": {"date": "2026-11-26", "tickets": len(tickets), "matched": matched, "matched_by_email_only": email_only,
                    "closed_before_rotation": len(v1_tickets), "closed_before_rotation_links": v1_link,
                    "full_identity": full_identity},
        "orders": {"cancelled_by_staff": getattr(w, "cancelled_by_staff", 0),
                   "cancelled_self_service": getattr(w, "cancelled_self_service", 0),
                   "reinstated_ids": getattr(w, "reinstated", []),
                   "cancelled_again_ids": getattr(w, "cancelled_again", []),
                   "admin_state": {s: n for s, n in q("SELECT state, count(*) FROM app.admin_orders_v GROUP BY 1 ORDER BY 1")}},
        "backlog_transactions": backlog_n,
        "source_rows": {t: q(f"SELECT count(*) FROM app.{t}")[0][0] for t in
                        ["customers", "addresses", "orders", "order_lines", "invoices", "invoice_lines", "payments", "refunds",
                         "support_tickets", "contracts", "contract_events", "products", "price_lists", "price_overrides"]},
        "warehouse_rows": {t: d(f"SELECT count(*) FROM raw.{t}")[0][0] for t in TABLES},
        "catalogue_days": d("SELECT count(DISTINCT business_date) FROM dump.catalogue_daily")[0][0],
    }
    con.close()
    return truth


def write_truth(truth):
    os.makedirs(f"{OUT}/truth", exist_ok=True)
    text = json.dumps(truth, indent=1, sort_keys=True, default=str) + "\n"
    with open(f"{OUT}/truth/production.json", "w") as f:
        f.write(text)
    inputs = hashlib.sha256()
    for root in ("/gen", BASE_REPO):
        for dirpath, dirnames, files in sorted(os.walk(root)):
            dirnames[:] = sorted(x for x in dirnames if x not in ("driver", "__pycache__", ".cdc", "build", ".gradle"))
            for name in sorted(files):
                p = os.path.join(dirpath, name)
                inputs.update(p.encode())
                with open(p, "rb") as f:
                    inputs.update(f.read())
    lock = {"inputs_sha256": inputs.hexdigest(), "truth_sha256": hashlib.sha256(text.encode()).hexdigest()}
    with open(f"{OUT}/production.lock", "w") as f:
        json.dump(lock, f, indent=1, sort_keys=True)
        f.write("\n")
    sums = []
    for name in ("pgdata.tar.zst", "warehouse.duckdb", "truth/production.json"):
        with open(f"{OUT}/{name}", "rb") as f:
            sums.append(f"{hashlib.sha256(f.read()).hexdigest()}  {name}")
    with open(f"{OUT}/SHA256SUMS", "w") as f:
        f.write("\n".join(sums) + "\n")
    expected = "/gen/late/truth.sha256"
    if os.path.exists(expected) and open(expected).read().strip():
        if open(expected).read().strip() != lock["truth_sha256"]:
            committed = "/gen/late/truth.expected.json"
            if os.path.exists(committed):
                want = json.load(open(committed))
                for key in sorted(set(want) | set(truth)):
                    a, b = json.dumps(want.get(key), sort_keys=True, default=str), json.dumps(truth.get(key), sort_keys=True, default=str)
                    if a != b:
                        print(f"truth differs at {key}:\n  committed {a[:600]}\n  generated {b[:600]}", flush=True)
            raise SystemExit("truth differs from the committed production.lock: regenerate sequences/cdcbridge/production-truth")
