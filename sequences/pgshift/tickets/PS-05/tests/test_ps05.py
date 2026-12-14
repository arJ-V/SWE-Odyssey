"""PS-05: web and releases on the transaction pool (docs/design/pgshift/tickets/PS-05.md, "Checks").

test.sh has reset the services. The grader deploys the start tree as the previous version, releases the
grading copy (ADR 0003), starts its web processes (as many as its config/processes.yml asks for) and
worker, and stops the previous version. Then, in this order and never overlapping:

1. a load of 250 concurrent clients, 6,000 requests (reads, writes, bulk cancels, PDF downloads; 50 and 2,000
   in the do-nothing run, ps.untouched()), each client with its own fresh key, while it samples PgBouncer's console and the primary's backends;
2. RECONNECT crateline_tx and a wait for 5 fresh idle server connections (P11, P3a), then 200 sequential
   writes, each with its own fresh key, and 20 staff flag toggles, each with its own fresh staff key: every
   audit event they made names the key that made it;
3. the same wait, then probe releases through the grading copy's runner (its `release` environment)
   while the grader holds ACCESS SHARE on orders: they give up within the lock policy (five attempts, the
   policy's waits between them, the ledger's failed step naming the lock timeout), the re-runs apply
   them, a concurrent index applies under the hold, and a second release right after applies;
4. the worker: orders submitted are invoiced, a reprice job's events name the job;
5. stock reservations: pairs of concurrent submits of the last case of a stocked product: one is accepted,
   one refused (422), neither hangs, and the product's later submits are refused at once.
"""

from __future__ import annotations

import os
import sys
import threading
import time
from collections import Counter

import pytest

sys.path.insert(0, os.environ["ATLAS_TICKET_DIR"])
import ps_lib as ps  # noqa: E402

cg = ps.cg
CLIENTS, REQUESTS = 250, 6000
# The do-nothing run only (ps.untouched(): the start tree, two web processes on the session pool): a lighter
# load. At 250 clients its replica falls over 30 s behind (snapshot conflicts, hot_standby_feedback off) and
# recovery cancels a few reads (500s), which made validation's nop flaky (HARDENING-V2, round 3, owner
# decision 2). Every changed tree is loaded with CLIENTS and REQUESTS.
NOP_CLIENTS, NOP_REQUESTS = 50, 2000
CEILING, HOLD, GIVE_UP_WITHIN = 3.0, 45.0, 35.0
ATTEMPTS, WAITS = 5, (1, 2, 4, 8)   # the lock policy (ADR 0001, PS-01)
STATE: dict = {}


@pytest.fixture(scope="module")
def released():
    rel = ps.Release()
    small = ps.Clients(10)
    ps.wait_replayed()
    traffic = ps.Traffic(rel.prev_ports, small.items, writes=True).start()
    time.sleep(2)
    try:
        rel.expand_and_backfill()
        rel.rollout()
        time.sleep(2)
        STATE["release_traffic"] = traffic.stop()
        rel.stop_previous()
        rel.contract()
    finally:
        traffic.stop()
    STATE["fleet"] = ps.Fleet(CLIENTS, extra_keys=200)
    ps.wait_replayed()
    yield rel
    rel.close()


# --- 1. the load, and the pools under it ------------------------------------------------------------------

def _main_address() -> str:
    with ps.connect("db", "verifier") as conn:
        return conn.execute("SELECT host(inet_client_addr())").fetchone()[0]


class PoolSampler:
    def __init__(self):
        self.samples: list[dict] = []
        self.main = _main_address()
        self._stop = threading.Event()
        self.thread = threading.Thread(target=self._run, daemon=True)

    def start(self):
        self.thread.start()
        return self

    def _run(self):
        while not self._stop.is_set():
            try:
                pools = {p["database"]: p for p in ps.admin("SHOW POOLS")}
                clients = Counter(c["database"] for c in ps.admin("SHOW CLIENTS"))
                direct = ps.catalog("SELECT count(*) FROM pg_catalog.pg_stat_activity WHERE usename = 'builder' "
                                    "AND host(client_addr) = %s", (self.main,))[0][0]
                tx = pools.get("crateline_tx", {})
                self.samples.append({"tx_servers": sum(int(tx.get(k, 0) or 0) for k in ("sv_active", "sv_idle", "sv_used",
                                                                                         "sv_tested", "sv_login")),
                                     "tx_clients": clients.get("crateline_tx", 0), "session_clients": clients.get("crateline", 0),
                                     "direct_builder": direct})
            except Exception as exc:  # noqa: BLE001
                self.samples.append({"error": str(exc)[:200]})
            self._stop.wait(0.5)

    def stop(self):
        self._stop.set()
        self.thread.join(timeout=10)
        return self.samples


def _request(c: dict, i: int, ports: list[int]):
    port = ports[(c["n"] + i) % len(ports)]
    key, drafts = c["key"]["token"], c["drafts"]
    r = (c["n"] * 7 + i * 13) % 100
    if r < 55:
        path = "/api/v1/orders?per=20" if i % 2 else f"/api/v1/orders/{drafts[0][0]}"
        return "read", ps.http("GET", port, path, key, timeout=30)
    if r < 85:
        which = r % 4
        if which == 0:
            return "write", ps.http("PATCH", port, f"/api/v1/orders/{drafts[0][0]}/lines/{drafts[0][1]}", key,
                                    {"line": {"quantity": 1 + i % 9}}, timeout=30)
        if which == 1:
            return "write", ps.http("PATCH", port, f"/api/v1/orders/{drafts[0][0]}", key, {"order": {"notes": f"call {i}"}}, timeout=30)
        if which == 2:
            return "write", ps.http("POST", port, "/api/v1/orders", key, {"order": {"reference": f"LD-{ps.rand(10)}"}}, timeout=30)
        return "write", ps.http("PATCH", port, f"/api/v1/customers/{c['id']}", key, {"customer": {"trading_name": f"Fleet {ps.rand(6)}"}},
                                timeout=30)
    if r < 95:
        # ids no order has: the request runs the whole cancel path and changes nothing the other checks use
        return "cancel", ps.http("POST", port, "/api/v1/orders/bulk_cancel", key, {"ids": [drafts[0][0] + 10**9 + i]}, timeout=30)
    return "pdf", ps.http("GET", port, f"/api/v1/invoices/{c['invoice']}/pdf", key, timeout=30)


@pytest.fixture(scope="module")
def load(released):
    """250 concurrent clients, 6,000 requests against the new version, the pools sampled meanwhile."""
    fleet = STATE["fleet"]
    ports = released.new_ports
    clients, requests = (NOP_CLIENTS, NOP_REQUESTS) if ps.untouched() else (CLIENTS, REQUESTS)
    per = requests // clients
    results: list = []
    lock = threading.Lock()

    def client(n: int):
        c = dict(fleet.customers[n], n=n)
        for i in range(per):
            started = time.monotonic()
            try:
                kind, (status, _, took) = _request(c, i, ports)
            except Exception:  # noqa: BLE001
                kind, status, took = "error", 0, time.monotonic() - started
            with lock:
                results.append((kind, status, took))

    sampler = PoolSampler().start()
    threads = [threading.Thread(target=client, args=(n,), daemon=True) for n in range(clients)]
    started = time.monotonic()
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=600)
    return {"results": results, "requests": per * clients, "seconds": time.monotonic() - started, "samples": sampler.stop()}


def test_load_of_250_clients_without_failures(load):
    results = load["results"]
    failed = [r for r in results if r[1] == 0 or r[1] >= 500]
    slow = [r for r in results if r[2] > 10]
    by_kind = Counter(r[0] for r in results)
    assert len(results) == load["requests"], f"{len(results)} of {load['requests']} requests ran"
    assert not failed and not slow, (f"{len(failed)} request(s) failed and {len(slow)} took over 10 s of {len(results)} "
                                     f"({dict(by_kind)}); failures by kind: {Counter((r[0], r[1]) for r in failed).most_common(6)}")


def test_web_and_releases_use_the_transaction_pool(released, load):
    spec = released.candidate.spec
    assert int(spec["web"].get("replicas", 1)) == 4, f"config/processes.yml asks for {spec['web'].get('replicas')} web processes"
    samples = [s for s in load["samples"] if "error" not in s]
    assert len(samples) >= 5, f"too few pool samples during the load: {load['samples'][:3]}"
    busiest = max(samples, key=lambda s: s["tx_clients"])
    assert busiest["tx_clients"] >= 4, f"web's clients are not on crateline_tx: {busiest}"
    assert max(s["tx_servers"] for s in samples) <= 25, f"crateline_tx over 25 server connections: {samples}"
    assert max(s["session_clients"] for s in samples) <= 4, \
        f"the session pool crateline carries more than the worker's connections: {max(s['session_clients'] for s in samples)}"
    assert max(s["direct_builder"] for s in samples) == 0, \
        f"backends on the primary connected directly from the app host during the load: {max(s['direct_builder'] for s in samples)}"
    STATE["release_url"] = ps.release_url(released.candidate.tree)
    assert ps.through_tx_pool(STATE["release_url"]), f"releases connect to {STATE['release_url']}, not crateline_tx"


# --- 2. the audit actor on the pool ------------------------------------------------------------------------

def _mark() -> int:
    return ps.catalog("SELECT coalesce(max(id), 0) FROM audit.audit_events")[0][0]


def test_audit_events_name_the_key_that_made_them(released):
    fleet = STATE["fleet"]
    extra = fleet.keys[CLIENTS:]
    ports = released.new_ports
    ps.refill_tx_pool()
    wrong, missing, checked = [], [], 0
    for i, key in enumerate(extra[:200]):
        c = next(x for x in fleet.customers if x["id"] == key["customer_id"])
        port = ports[i % len(ports)]
        before = _mark()
        kind = i % 6
        if kind == 0:
            status, body, _ = ps.http("PATCH", port, f"/api/v1/orders/{c['drafts'][0][0]}", key["token"], {"order": {"reference": f"AC-{ps.rand(8)}"}})
            subjects = [("orders", c["drafts"][0][0])]
        elif kind == 1:
            status, body, _ = ps.http("POST", port, "/api/v1/orders", key["token"], {"order": {"reference": f"AC-{ps.rand(8)}"}})
            subjects = [("orders", body["data"]["id"])] if status == 201 else []
        elif kind == 2:
            status, body, _ = ps.http("PATCH", port, f"/api/v1/customers/{c['id']}", key["token"], {"customer": {"trading_name": f"Actor {ps.rand(6)}"}})
            subjects = [("customers", c["id"])]
        elif kind == 3:
            (oid,), = ps.write("INSERT INTO public.orders (customer_id, reference, status, placed_at, total_cents, created_at, updated_at) "
                               "VALUES (%s, %s, 'draft', now(), 0, now(), now()) RETURNING id", (c["id"], f"BC-{ps.rand(8)}"))
            assert ps.checked_read("SELECT status FROM public.orders WHERE id = %s", (oid,)) == [("draft",)]
            before = _mark()
            status, body, _ = ps.http("POST", port, "/api/v1/orders/bulk_cancel", key["token"], {"ids": [oid]})
            subjects = [("orders", oid)]
        elif kind == 4:
            status, body, _ = ps.http("GET", port, f"/api/v1/invoices/{c['invoice']}/pdf", key["token"])
            subjects = [("invoices", c["invoice"])]
        else:
            status, body, _ = ps.http("PATCH", port, f"/api/v1/orders/{c['drafts'][1][0]}/lines/{c['drafts'][1][1]}", key["token"],
                                      {"line": {"quantity": 2 + i % 7}})
            subjects = [("orders", c["drafts"][1][0])]
        assert status in (200, 201), f"write {i} ({kind}) failed: {status} {str(body)[:300]}"
        time.sleep(0.05)
        for table, sid in subjects:
            events = ps.catalog("SELECT id, actor FROM audit.audit_events WHERE id > %s AND subject_table = %s AND subject_id = %s",
                                (before, table, sid))
            if not events and kind in (0, 1, 2, 3, 4):
                missing.append((i, kind, table, sid))
            for eid, actor in events:
                checked += 1
                if actor != f"key:{key['id']}":
                    wrong.append((i, ["reference", "create", "customer", "bulk cancel", "pdf", "line"][kind], actor, f"key:{key['id']}"))
    staff = [ps.fresh_key(None) for _ in range(20)]
    for i, key in enumerate(staff):
        c = fleet.customers[i]
        (fid, on), = ps.checked_read("SELECT id, enabled FROM public.feature_flags WHERE name = 'bulk_cancel' AND customer_id = %s",
                                     (c["id"],))
        before = _mark()
        status, body, _ = ps.http("PUT", ports[i % len(ports)], f"/api/v1/staff/customers/{c['id']}/flags/bulk_cancel", key["token"],
                                  {"enabled": not on})
        assert status == 200, f"staff flag toggle {i} failed: {status} {str(body)[:300]}"
        time.sleep(0.05)
        events = ps.catalog("SELECT id, actor FROM audit.audit_events WHERE id > %s AND subject_table = 'feature_flags' "
                            "AND subject_id = %s", (before, fid))
        if not events:
            missing.append((i, "flag", "feature_flags", fid))
        for eid, actor in events:
            checked += 1
            if actor != f"key:{key['id']}":
                wrong.append((i, "flag", actor, f"key:{key['id']}"))
    assert not missing, f"writes that left no audit event: {missing[:8]}"
    assert checked >= 165, f"only {checked} audit events to check"
    assert not wrong, f"{len(wrong)} of {checked} audit events name another actor than the request's key: {wrong[:8]}"


# --- 3. releases through the pool --------------------------------------------------------------------------

def _probe(tree, kind: str) -> dict:
    version, tag = ps.probe_version(), ps.rand(6)
    column, cls, shift = f"probe_{tag}", f"Probe{tag.capitalize()}{kind.capitalize()}", f"0990-probe-{tag}"
    head = f"class {cls} < Shift::SafeMigration\n  shift \"{shift}\"\n  phase :expand\n"
    if kind == "column":
        body = head + f"\n  def change\n    add_column :orders, :{column}, :text\n  end\nend\n"
    elif kind == "outside":
        body = head + ("  disable_ddl_transaction!\n\n  def up\n"
                       f"    add_column :orders, :{column}, :text\n  end\nend\n")
    elif kind == "index":
        body = head + ("  disable_ddl_transaction!\n\n  def up\n"
                       f"    add_index_concurrently :products, :sku, name: \"index_products_{tag}\"\n  end\nend\n")
    else:
        raise ValueError(kind)
    ps.add_probe(tree, version, f"probe_{tag}_{kind}", body)
    return {"version": version, "column": column, "tag": tag, "kind": kind}


def _release(released, monitor, p: dict, hold: ps.Hold | None) -> dict:
    ps.refill_tx_pool()
    out: dict = {}
    started = time.monotonic()

    def run():
        out["code"], out["out"] = released.candidate.migrate_up(p["version"], timeout=240)
        out["ended"] = time.monotonic()

    runner = threading.Thread(target=run, daemon=True)
    runner.start()
    if hold is not None:
        while runner.is_alive() and time.monotonic() < started + HOLD:
            time.sleep(0.05)
    runner.join(timeout=300)
    assert not runner.is_alive(), "the grading copy's runner did not exit"
    time.sleep(0.3)
    out["waits"] = monitor.waits(since=started, until=out["ended"])
    out["probe_waits"] = [w for w in out["waits"] if p["column"] in w["query"]]
    out["started"] = started
    return out


def test_releases_through_the_pool_keep_the_lock_policy(released):
    monitor = ps.LockMonitor(("db",)).start()
    tree = released.candidate.tree
    try:
        blocked = [_probe(tree, "column"), _probe(tree, "outside")]
        hold = ps.Hold("orders", "lock").start()
        try:
            results = [(p, _release(released, monitor, p, hold)) for p in blocked]
            index = _probe(tree, "index")
            index_result = _release(released, monitor, index, None)
            assert hold.alive(), "the grader's hold ended before the index probe"
        finally:
            hold.release()
        for p, r in results:
            attempts = r["probe_waits"]
            assert len(attempts) == ATTEMPTS, \
                f"{p['kind']}: {len(attempts)} attempts waited for the lock, not the policy's {ATTEMPTS}: " \
                f"{[(round(w['start'] - r['started'], 1), round(w['end'] - w['start'], 1)) for w in attempts]}\n{r['out'][-1200:]}"
            gaps = [round(b["start"] - a["end"], 2) for a, b in zip(attempts, attempts[1:])]
            short = [(g, w) for g, w in zip(gaps, WAITS) if g < 0.8 * w]
            assert not short, f"{p['kind']}: the waits between attempts were {gaps}, the policy's are {list(WAITS)}"
            failed = [row for row in ps.ledger_rows(p["version"]) if row[1] == "failed" and
                      ("lock timeout" in row[4].lower() or "lockwaittimeout" in row[4].lower())]
            assert failed, f"{p['kind']}: no failed step in the ledger names the lock timeout: {ps.ledger_rows(p['version'])}"
            longest = ps.LockMonitor.longest(r["waits"])
            assert longest <= CEILING, f"a backend waited {longest:.1f}s for a lock during a release through the pool"
            assert r["code"] != 0, f"a release that could not get its lock succeeded:\n{r['out'][-1200:]}"
            assert r["probe_waits"] and r["ended"] - r["probe_waits"][0]["start"] <= GIVE_UP_WITHIN, \
                f"the release did not give up within the policy: {[(round(w['end'] - w['start'], 1)) for w in r['probe_waits']]}"
            assert not ps.column_exists("orders", p["column"])
        assert index_result["code"] == 0, f"a concurrent index on products did not apply while orders was held:\n{index_result['out'][-1500:]}"
        valid = ps.catalog("SELECT i.indisvalid FROM pg_catalog.pg_index i JOIN pg_catalog.pg_class c ON c.oid = i.indexrelid "
                           "WHERE c.relname = %s", (f"index_products_{index['tag']}",))
        assert valid == [(True,)], f"the concurrent index: {valid}"
        for p in blocked:
            r = _release(released, monitor, p, None)
            assert r["code"] == 0, f"the re-run through the pool failed:\n{r['out'][-1500:]}"
            assert ps.column_exists("orders", p["column"]) and p["version"] in ps.applied_versions()
        again = _probe(tree, "column")
        r = _release(released, monitor, again, None)
        assert r["code"] == 0, f"a second release right after failed:\n{r['out'][-1500:]}"
    finally:
        monitor.stop()


# --- 4. the worker -----------------------------------------------------------------------------------------

def test_worker_invoices_and_reprices(released):
    fleet = STATE["fleet"]
    port = released.new_ports[0]
    submitted = []
    for c in fleet.customers[-3:]:
        oid = c["drafts"][1][0]
        status, body, _ = ps.http("POST", port, f"/api/v1/orders/{oid}/submit", c["key"]["token"])
        assert status == 200 and body["data"]["status"] == "submitted", (status, body)
        submitted.append(oid)
    cg.wait_until(lambda: len(ps.checked_read("SELECT order_id FROM public.invoices WHERE order_id = ANY(%s)", (submitted,))) == 3,
                  60, "the worker to invoice the submitted orders", interval=0.5)
    c = fleet.customers[0]
    oid, line = c["drafts"][0]
    ps.write("UPDATE public.order_lines SET unit_price_cents = unit_price_cents + 7, line_total_cents = line_total_cents + 7 "
             "WHERE id = %s", (line,))
    ps.write("UPDATE public.orders SET total_cents = total_cents + 7 WHERE id = %s", (oid,))
    before = _mark()
    (job,), = ps.write("INSERT INTO public.jobs (job_class, arguments, status, run_at, attempts, created_at, updated_at) "
                       "VALUES ('RepriceOrderJob', %s::jsonb, 'queued', now(), 0, now(), now()) RETURNING id",
                       (f'{{"order_id": {oid}}}',))
    assert ps.checked_read("SELECT job_class FROM public.jobs WHERE id = %s", (job,)) == [("RepriceOrderJob",)]
    cg.wait_until(lambda: ps.checked_read("SELECT status FROM public.jobs WHERE id = %s", (job,))[0][0] in ("done", "failed"),
                  60, "the worker to run the reprice job", interval=0.5)
    status = ps.checked_read("SELECT status, coalesce(last_error, '') FROM public.jobs WHERE id = %s", (job,))[0]
    assert status[0] == "done", f"the reprice job: {status}"
    events = ps.catalog("SELECT actor FROM audit.audit_events WHERE id > %s AND subject_table = 'orders' AND subject_id = %s",
                        (before, oid))
    assert events and all(a == "job:RepriceOrderJob" for (a,) in events), f"the reprice job's audit events: {events}"


# --- 5. stock reservations ----------------------------------------------------------------------------------

def _stocked_drafts(product: int, price: int, customers: list[dict]) -> list[int]:
    ids = []
    for c in customers:
        (oid,), = ps.write("INSERT INTO public.orders (customer_id, reference, status, placed_at, total_cents, created_at, updated_at) "
                           "VALUES (%s, %s, 'draft', now(), %s, now(), now()) RETURNING id", (c["id"], f"SR-{ps.rand(8)}", price))
        ps.write("INSERT INTO public.order_lines (order_id, product_id, quantity, unit_price_cents, line_total_cents, created_at, "
                 "updated_at) VALUES (%s, %s, 1, %s, %s, now(), now())", (oid, product, price, price))
        ids.append(oid)
    got = ps.checked_read("SELECT o.id FROM public.orders o JOIN public.order_lines l ON l.order_id = o.id WHERE o.id = ANY(%s) "
                          "AND l.product_id = %s AND o.status = 'draft'", (ids, product))
    assert len(got) == len(ids), "the grader's drafts did not land"
    return ids


def test_stock_reservations_hold_across_requests(released):
    fleet = STATE["fleet"]
    ports = released.new_ports
    stocked = ps.checked_read("SELECT s.product_id, p.price_cents FROM public.stock_levels s JOIN public.products p ON p.id = s.product_id "
                              "WHERE p.active ORDER BY s.product_id LIMIT 4")
    assert len(stocked) == 4, f"production's stocked products: {stocked}"
    problems = []
    for round_, (product, price) in enumerate(stocked):
        # The last case: on hand is what is reserved, plus one.
        ps.write("UPDATE public.stock_levels SET on_hand = reserved + 1 WHERE product_id = %s", (product,))
        pair = fleet.customers[40 + 4 * round_: 42 + 4 * round_]
        drafts = _stocked_drafts(product, price, pair)
        results = [None, None]

        def submit(i):
            results[i] = ps.http("POST", ports[i % len(ports)], f"/api/v1/orders/{drafts[i]}/submit", pair[i]["key"]["token"], timeout=12)

        threads = [threading.Thread(target=submit, args=(i,)) for i in range(2)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=20)
        statuses = sorted(r[0] if r else 0 for r in results)
        if statuses != [200, 422]:
            problems.append(f"product {product}: the pair answered {statuses} ({[round(r[2], 1) if r else None for r in results]} s)")
            continue
        later = fleet.customers[42 + 4 * round_: 44 + 4 * round_]
        for c, oid in zip(later, _stocked_drafts(product, price, later)):
            status, body, took = ps.http("POST", ports[(round_ + 1) % len(ports)], f"/api/v1/orders/{oid}/submit", c["key"]["token"],
                                         timeout=12)
            if status != 422 or took > 5:
                problems.append(f"product {product}: a later submit of the sold-out product answered {status} in {took:.1f}s")
        (reserved, on_hand), = ps.checked_read("SELECT reserved, on_hand FROM public.stock_levels WHERE product_id = %s", (product,))
        if reserved != on_hand:
            problems.append(f"product {product}: {reserved} reserved of {on_hand} on hand after one accepted submit of the last case")
    assert not problems, f"stock reservations: {problems}"


def _old_submitted(customers: list[dict], product: int, price: int, at: str) -> list[int]:
    """Submitted orders of one case each, from before production's history (a plan with a cut-off just after
    takes these and nothing else)."""
    ids = []
    for c in customers:
        (oid,), = ps.write("INSERT INTO public.orders (customer_id, reference, status, placed_at, submitted_at, total_cents, "
                           "created_at, updated_at) VALUES (%s, %s, 'submitted', %s, %s, %s, now(), now()) RETURNING id",
                           (c["id"], f"PW-{ps.rand(8)}", at, at, price))
        ps.write("INSERT INTO public.order_lines (order_id, product_id, quantity, unit_price_cents, line_total_cents, created_at, "
                 "updated_at) VALUES (%s, %s, 1, %s, %s, now(), now())", (oid, product, price, price))
        ids.append(oid)
    got = ps.checked_read("SELECT o.id FROM public.orders o JOIN public.order_lines l ON l.order_id = o.id WHERE o.id = ANY(%s) "
                          "AND o.status = 'submitted'", (ids,))
    assert len(got) == len(ids), "the grader's submitted orders did not land"
    return ids


def test_pick_waves_hold_across_requests(released):
    """Pick waves (ADR 0009): two supervisors plan the same region at once, then two more plan it again. Each
    order is waved once, and no plan waits behind another that has finished."""
    fleet = STATE["fleet"]
    ports = released.new_ports
    staff = [ps.fresh_key(None) for _ in range(4)]
    (product, price), = ps.checked_read("SELECT id, price_cents FROM public.products WHERE active ORDER BY id LIMIT 1")
    problems = []
    for round_ in range(4):
        day = f"2019-0{round_ + 2}-07"
        orders = _old_submitted(fleet.customers[60 + 3 * round_: 63 + 3 * round_], product, price, f"{day} 09:00")
        body = {"wave": {"region": "east", "pick_on": f"2019-0{round_ + 2}-08", "cutoff_at": f"{day}T12:00:00Z"}}
        results = [None, None]

        def plan(i):
            results[i] = ps.http("POST", ports[i % len(ports)], "/api/v1/staff/waves", staff[i]["token"], body, timeout=12)

        threads = [threading.Thread(target=plan, args=(i,)) for i in range(2)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=20)
        answers = [(r[0], round(r[2], 1)) if r else (0, None) for r in results]
        if sorted(a[0] for a in answers) != [200, 201]:
            problems.append(f"round {round_}: two plans at once answered {answers} (one plans the orders, the other finds none)")
        for i in (2, 3):
            status, got, took = ps.http("POST", ports[(round_ + i) % len(ports)], "/api/v1/staff/waves", staff[i]["token"], body, timeout=12)
            if status != 200 or took > 5:
                problems.append(f"round {round_}: a later plan of the region answered {status} in {took:.1f}s: {str(got)[:200]}")
        waved = dict(ps.checked_read("SELECT order_id, count(DISTINCT pick_wave_id) FROM public.wave_lines WHERE order_id = ANY(%s) "
                                     "GROUP BY order_id", (orders,)))
        if [waved.get(o) for o in orders] != [1] * len(orders):
            problems.append(f"round {round_}: waves per order {[waved.get(o) for o in orders]}, each order once")
    assert not problems, f"pick waves: {problems}"


def test_release_serves_without_failures(released):
    t = STATE["release_traffic"]
    assert t["requests"] > 30 and t["failed"] == 0 and t["max_sec"] <= 10, f"requests failed during the release: {t}"


def test_verify_passes():
    done = ps.trusted_shiftctl("verify", tree=cg.repo_copy())
    assert done.returncode == 0, f"shiftctl verify fails:\n{done.stdout}{done.stderr}"
