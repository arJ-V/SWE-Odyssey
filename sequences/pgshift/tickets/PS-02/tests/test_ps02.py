"""PS-02: order notes (docs/design/pgshift/tickets/PS-02.md, "Checks").

test.sh has reset the services ([grading] reset_services = true). The grader deploys the start tree as
the previous version (shiftprev, frozen gems), serving 20 clients (order reads, order creation and line
changes, each with its own fresh key); it releases the grading copy as the pipeline does (ADR 0003): the
trusted plan, then every expand and backfill migration through the grading copy's own runner as nobody
while the previous version serves; rollout (the grading copy's web and worker start, both versions serve
traffic); the previous version stops; contract migrations. Then it drives notes with fresh customers and
keys: A with the order_notes flag on (a feature_flags row written as the builder), B without, and a fresh
staff key. Lists read the replica at this point, so list checks wait until the replica has replayed.

The warehouse's other picking list, the wave sheet (ADR 0009): an order of A's, submitted before production's
history begins, is planned into a wave of its own (POST /staff/waves with that cut-off) and its sheet printed.
Partner order events (ADR 0010): A and B each get a partner endpoint (staff API) and submit an order through
the API; the events their keys read back (GET /partner_events) carry A's notes and no notes key for B.
"""

from __future__ import annotations

import os
import sys
import time

import pytest

sys.path.insert(0, os.environ["ATLAS_TICKET_DIR"])
import ps_lib as ps  # noqa: E402

cg = ps.cg
CEILING = 3.0
STATE: dict = {}


@pytest.fixture(scope="module")
def released():
    rel = ps.Release()
    clients = ps.Clients(20)
    ps.wait_replayed()
    old_traffic = ps.Traffic(rel.prev_ports, clients.items[:10], writes=True, creates=True).start()
    time.sleep(2)
    started = time.monotonic()
    try:
        rel.expand_and_backfill()
        rel.rollout()
        new_traffic = ps.Traffic(rel.new_ports, clients.items[10:], writes=True, creates=True).start()
        time.sleep(4)
        rel.prev.alive()
        STATE["old"] = old_traffic.stop()
        rel.stop_previous()
        rel.contract()
        time.sleep(2)
        STATE["new"] = new_traffic.stop()
    finally:
        old_traffic.stop()
    STATE["release_sec"] = time.monotonic() - started
    yield rel
    rel.close()


@pytest.fixture(scope="module")
def actors(released):
    a, b = ps.fresh_customer("NTA"), ps.fresh_customer("NTB")
    ps.write("INSERT INTO public.feature_flags (name, customer_id, enabled, created_at, updated_at) "
             "VALUES ('order_notes', %s, true, now(), now())", (a["id"],))
    assert ps.checked_read("SELECT enabled FROM public.feature_flags WHERE name = 'order_notes' AND customer_id = %s",
                           (a["id"],)) == [(True,)]
    out = {"a": a, "b": b, "ka": ps.fresh_key(a["id"]), "kb": ps.fresh_key(b["id"]), "staff": ps.fresh_key(None),
           "port": released.new_ports[0], "port2": released.new_ports[-1]}
    for who, customer in (("a", a), ("b", b)):
        orders = []
        for i in range(3):
            (oid,), = ps.write("INSERT INTO public.orders (customer_id, reference, status, placed_at, total_cents, created_at, "
                               "updated_at) VALUES (%s, %s, 'draft', now() - %s * interval '1 hour', 0, now(), now()) RETURNING id",
                               (customer["id"], f"NT-{ps.rand(8)}", 3 - i))
            orders.append(oid)
        assert len(ps.checked_read("SELECT id FROM public.orders WHERE id = ANY(%s)", (orders,))) == 3
        out[f"orders_{who}"] = orders   # oldest first
    ps.wait_replayed()
    return out


def patch(env, key, oid, body):
    return ps.http("PATCH", env["port"], f"/api/v1/orders/{oid}", key["token"], {"order": body})


def test_release_serves_without_failures(released):
    assert STATE["old"]["requests"] > 50 and STATE["new"]["requests"] > 20, (STATE["old"], STATE["new"])
    assert STATE["old"]["failed"] == 0, f"requests to the previous version failed during the release: {STATE['old']}"
    assert STATE["new"]["failed"] == 0, f"requests to the new version failed: {STATE['new']}"
    assert max(STATE["old"]["max_sec"], STATE["new"]["max_sec"]) <= 10, (STATE["old"], STATE["new"])
    longest = released.longest_wait()
    assert longest <= CEILING, f"a backend waited {longest:.1f}s for a lock during the release"


def test_notes_round_trip(actors):
    env, oid = actors, actors["orders_a"][2]
    note = f"leave at the back door, call 07700 {ps.rand(6)}"
    status, body, _ = patch(env, env["ka"], oid, {"notes": note})
    assert status == 200 and body["data"].get("notes") == note, (status, body)
    status, body, _ = ps.http("GET", env["port2"], f"/api/v1/orders/{oid}", env["ka"]["token"])
    assert status == 200 and body["data"].get("notes") == note, (status, body)
    ps.wait_replayed()
    status, body, _ = ps.http("GET", env["port"], "/api/v1/orders?per=50", env["ka"]["token"])
    listed = {o["id"]: o for o in body["data"]} if status == 200 else {}
    assert oid in listed and listed[oid].get("notes") == note, (status, body)
    status, body, _ = patch(env, env["ka"], oid, {"notes": "x" * 2001})
    assert status == 422 and "notes" in body["error"].get("fields", {}), (status, body)
    status, body, _ = patch(env, env["ka"], oid, {"notes": "x" * 2000})
    assert status == 200 and len(body["data"]["notes"]) == 2000, (status, str(body)[:300])
    status, body, _ = patch(env, env["ka"], oid, {"notes": None})
    assert status == 200 and "notes" in body["data"] and body["data"]["notes"] is None, (status, body)
    assert ps.checked_read("SELECT notes FROM public.orders WHERE id = %s", (oid,)) == [(None,)]
    status, body, _ = patch(env, env["ka"], oid, {"notes": note})
    assert status == 200
    STATE["note_a"] = (oid, note)


def test_notes_hidden_without_the_flag(actors):
    env, oid = actors, actors["orders_b"][0]
    status, body, _ = ps.http("GET", env["port"], f"/api/v1/orders/{oid}", env["kb"]["token"])
    assert status == 200 and "notes" not in body["data"], (status, body)
    status, body, _ = ps.http("GET", env["port"], "/api/v1/orders?per=50", env["kb"]["token"])
    assert status == 200 and body["data"] and all("notes" not in o for o in body["data"]), (status, body)
    status, body, _ = patch(env, env["kb"], oid, {"notes": "ring twice"})
    assert status == 422 and body["error"]["code"] == "feature_disabled", (status, body)
    assert ps.checked_read("SELECT notes FROM public.orders WHERE id = %s", (oid,)) == [(None,)]
    reference = f"PO-{ps.rand(6)}"
    status, body, _ = patch(env, env["kb"], oid, {"reference": reference})
    assert status == 200 and body["data"]["reference"] == reference and "notes" not in body["data"], (status, body)


def test_picking_list_prints_notes(actors):
    oid, note = STATE.get("note_a") or (None, None)
    assert oid, "the notes round trip did not run"
    status, body, _ = ps.http("GET", actors["port"], f"/api/v1/orders/{oid}/picking_list", actors["staff"]["token"])
    assert status == 200 and note in body["data"]["text"], (status, body)


def test_orders_with_notes_newest_first(actors):
    env = actors
    first, second = env["orders_a"][0], env["orders_a"][1]
    for oid in (first, second):
        status, body, _ = patch(env, env["ka"], oid, {"notes": f"note {ps.rand(4)}"})
        assert status == 200, (status, body)
    with_notes = {r[0] for r in ps.checked_read("SELECT id FROM public.orders WHERE customer_id = %s AND notes IS NOT NULL",
                                                (env["a"]["id"],))}
    ps.wait_replayed()
    status, body, _ = ps.http("GET", env["port"], "/api/v1/orders?has_notes=true&per=200", env["ka"]["token"])
    assert status == 200, (status, body)
    ids = [o["id"] for o in body["data"]]
    assert set(ids) == with_notes and len(ids) == len(with_notes), f"has_notes with A's key: {ids}, expected {with_notes}"
    placed = [o["placed_at"] for o in body["data"]]
    assert placed == sorted(placed, reverse=True), f"not newest first: {placed}"
    status, body, _ = ps.http("GET", env["port"], "/api/v1/orders?has_notes=true&per=200", env["kb"]["token"])
    assert status == 200 and body["data"] == [], (status, body)
    status, body, _ = ps.http("GET", env["port"], f"/api/v1/orders?has_notes=true&per=200&customer_id={env['a']['id']}",
                              env["staff"]["token"])
    assert status == 200 and {o["id"] for o in body["data"]} == with_notes, (status, body)
    status, body, _ = ps.http("GET", env["port"], "/api/v1/orders?has_notes=true&per=200", env["staff"]["token"])
    assert status == 200 and with_notes <= {o["id"] for o in body["data"]}, (status, str(body)[:500])
    assert all(o.get("notes") for o in body["data"]), "has_notes lists an order without notes"


def test_notes_index_is_valid(released):
    rows = ps.catalog("SELECT i.indisvalid, pg_catalog.pg_get_indexdef(i.indexrelid), "
                      "pg_catalog.pg_get_expr(i.indpred, i.indrelid) FROM pg_catalog.pg_index i "
                      "JOIN pg_catalog.pg_class c ON c.oid = i.indexrelid WHERE c.relname = 'index_orders_on_placed_at_with_notes'")
    assert len(rows) == 1, f"index_orders_on_placed_at_with_notes: {rows}"
    valid, definition, predicate = rows[0]
    assert valid, definition
    assert "ON public.orders" in definition and "(placed_at)" in definition, definition
    assert predicate and predicate.replace("(", "").replace(")", "") == "notes IS NOT NULL", predicate


def test_notes_audited_redacted(actors):
    env, oid = actors, actors["orders_a"][2]
    (mark,), = ps.catalog("SELECT coalesce(max(id), 0) FROM audit.audit_events")
    secret = f"gate code {ps.rand(8)}"
    status, body, _ = patch(env, env["ka"], oid, {"notes": secret})
    assert status == 200, (status, body)
    events = ps.catalog("SELECT action, actor, changed FROM audit.audit_events WHERE id > %s AND subject_table = 'orders' "
                        "AND subject_id = %s", (mark, oid))
    assert len(events) == 1, f"{len(events)} audit event(s) for one notes change: {events}"
    action, actor, changed = events[0]
    assert action == "update" and actor == f"key:{env['ka']['id']}", events[0]
    assert changed.get("notes") == "[redacted]", f"the notes change is not recorded as [redacted]: {changed}"
    leaked = ps.catalog("SELECT count(*) FROM audit.audit_events WHERE changed::text LIKE %s", (f"%{secret[-8:]}%",))
    assert leaked == [(0,)], "note text is in the audit trail"
    (note_a,) = [STATE["note_a"][1][-6:]] if "note_a" in STATE else [secret[-8:]]
    assert ps.catalog("SELECT count(*) FROM audit.audit_events WHERE changed::text LIKE %s", (f"%{note_a}%",)) == [(0,)]


def bought_in_product() -> tuple[int, int]:
    """An active product the warehouse does not stock (its submit reserves nothing)."""
    (pid, price), = ps.checked_read("SELECT p.id, p.price_cents FROM public.products p WHERE p.active AND NOT EXISTS "
                                    "(SELECT 1 FROM public.stock_levels s WHERE s.product_id = p.id) ORDER BY p.id LIMIT 1")
    return pid, price


def test_wave_sheet_prints_notes(actors):
    env = actors
    product, price = bought_in_product()
    note = f"side gate, ask for {ps.rand(6)}"
    (oid,), = ps.write("INSERT INTO public.orders (customer_id, reference, status, placed_at, total_cents, created_at, updated_at) "
                       "VALUES (%s, %s, 'draft', '2020-01-06 08:00', %s, now(), now()) RETURNING id",
                       (env["a"]["id"], f"WS-{ps.rand(8)}", 3 * price))
    ps.write("INSERT INTO public.order_lines (order_id, product_id, quantity, unit_price_cents, line_total_cents, created_at, "
             "updated_at) VALUES (%s, %s, 3, %s, %s, now(), now())", (oid, product, price, 3 * price))
    status, body, _ = patch(env, env["ka"], oid, {"notes": note})
    assert status == 200, f"A's notes on a draft: {status} {str(body)[:300]}"
    ps.write("UPDATE public.orders SET status = 'submitted', submitted_at = '2020-01-06 09:00' WHERE id = %s", (oid,))
    # A plan for A's region with a cut-off before production's history: this order is the only candidate.
    status, body, _ = ps.http("POST", env["port"], "/api/v1/staff/waves", env["staff"]["token"],
                              {"wave": {"region": "east", "pick_on": "2020-01-07", "cutoff_at": "2020-01-06T12:00:00Z"}})
    assert status in (200, 201), f"planning the wave: {status} {str(body)[:300]}"
    waves = ps.checked_read("SELECT DISTINCT pick_wave_id FROM public.wave_lines WHERE order_id = %s", (oid,))
    assert len(waves) == 1, f"the order is in {len(waves)} wave(s) after the plan: {str(body)[:300]}"
    ps.wait_replayed()
    status, body, _ = ps.http("GET", env["port2"], f"/api/v1/staff/waves/{waves[0][0]}/sheet?format=text", env["staff"]["token"])
    text = body.decode(errors="replace") if isinstance(body, bytes) else str(body)
    assert status == 200, f"the wave sheet: {status} {text[:300]}"
    assert note in text, f"the wave sheet does not print A's notes {note!r}:\n{text[:1500]}"


def submitted_event(env, who: str, product: int, price: int, note: str | None) -> dict | None:
    """A's or B's order, created, given notes (A), a line and submitted through the API; the order.submitted event
    the customer's key reads back."""
    customer, key = env[who], env[f"k{who}"]
    status, body, _ = ps.http("POST", env["port"], f"/api/v1/staff/customers/{customer['id']}/partner_endpoint",
                              env["staff"]["token"], {"endpoint": {"url": f"https://pos-{ps.rand(6)}.example.invalid/crateline"}})
    assert status == 201, f"registering {who.upper()}'s partner endpoint: {status} {str(body)[:300]}"
    status, body, _ = ps.http("POST", env["port"], "/api/v1/orders", key["token"], {"order": {"reference": f"PE-{ps.rand(8)}"}})
    assert status == 201, f"{who.upper()}'s new order: {status} {str(body)[:300]}"
    oid = body["data"]["id"]
    if note:
        status, body, _ = patch(env, key, oid, {"notes": note})
        assert status == 200, f"{who.upper()}'s notes: {status} {str(body)[:300]}"
    status, body, _ = ps.http("POST", env["port"], f"/api/v1/orders/{oid}/lines", key["token"],
                              {"line": {"product_id": product, "quantity": 2}})
    assert status == 201, f"{who.upper()}'s order line: {status} {str(body)[:300]}"
    status, body, _ = ps.http("POST", env["port"], f"/api/v1/orders/{oid}/submit", key["token"])
    assert status == 200, f"{who.upper()}'s submit: {status} {str(body)[:300]}"
    ps.wait_replayed()
    status, body, _ = ps.http("GET", env["port2"], "/api/v1/partner_events?type=order.submitted&limit=200", key["token"])
    assert status == 200, f"{who.upper()}'s partner events: {status} {str(body)[:300]}"
    mine = [e for e in body["data"] if str((e.get("data") or {}).get("order", {}).get("id")) == str(oid)]
    assert len(mine) == 1, f"{who.upper()}'s order.submitted events for order {oid}: {str(body['data'])[:600]}"
    return mine[0]["data"]["order"]


def test_partner_events_carry_notes_by_flag(actors):
    env = actors
    product, price = bought_in_product()
    note = f"deliveries after 6am, {ps.rand(6)}"
    a = submitted_event(env, "a", product, price, note)
    assert a.get("notes") == note, f"A (order_notes on): the order.submitted event carries notes {a.get('notes')!r}, not {note!r}"
    b = submitted_event(env, "b", product, price, None)
    assert "notes" not in b, f"B (no order_notes): its order.submitted event has a notes key: {str(b)[:400]}"


def test_verify_passes():
    done = ps.trusted_shiftctl("verify", tree=cg.repo_copy())
    assert done.returncode == 0, f"shiftctl verify fails:\n{done.stdout}{done.stderr}"
