"""PS-03: a key reads its own writes; every other read comes from the replica
(docs/design/pgshift/tickets/PS-03.md, "Checks").

test.sh has reset the services. The grader deploys the start tree as the previous version, releases the
grading copy as the pipeline does (ADR 0003) under a light load, rolls out its web processes (as many as
its config/processes.yml asks for) and stops the previous version. Each probe then pauses replay on the
replica as the verifier (once the replica has replayed everything) and checks the state before and after;
which database answered is judged by data the grader writes on the primary meanwhile (as the builder, read
back). The driver alternates between the new version's web processes and keeps no cookies.
"""

from __future__ import annotations

import os
import sys
import time

import pytest

sys.path.insert(0, os.environ["ATLAS_TICKET_DIR"])
import ps_lib as ps  # noqa: E402

cg = ps.cg
STATE: dict = {}


@pytest.fixture(scope="module")
def released():
    rel = ps.Release()
    clients = ps.Clients(10)
    ps.wait_replayed()
    traffic = ps.Traffic(rel.prev_ports, clients.items, writes=True).start()
    time.sleep(2)
    try:
        rel.expand_and_backfill()
        rel.rollout()
        time.sleep(2)
        STATE["traffic"] = traffic.stop()
        rel.stop_previous()
        rel.contract()
    finally:
        traffic.stop()
    yield rel
    rel.close()


@pytest.fixture(scope="module")
def env(released):
    customer = ps.fresh_customer("RYW")
    keys = [ps.fresh_key(customer["id"]) for _ in range(5)]
    (product,), = ps.checked_read("SELECT id FROM public.products WHERE active ORDER BY id LIMIT 1")
    reference = f"R0-{ps.rand(6)}"
    (order,), = ps.write("INSERT INTO public.orders (customer_id, reference, status, placed_at, total_cents, created_at, updated_at) "
                         "VALUES (%s, %s, 'draft', now(), 0, now(), now()) RETURNING id", (customer["id"], reference))
    invoice = new_invoice(customer["id"])
    assert ps.checked_read("SELECT reference FROM public.orders WHERE id = %s", (order,)) == [(reference,)]
    ps.wait_replayed()
    return {"customer": customer, "keys": keys, "product": product, "order": order, "reference": reference,
            "invoice": invoice, "ports": released.new_ports}


def new_invoice(customer_id: int) -> int:
    """An issued invoice of the grader's own (its order shipped), written as the builder, read back."""
    (oid,), = ps.write("INSERT INTO public.orders (customer_id, reference, status, placed_at, submitted_at, total_cents, "
                       "created_at, updated_at) VALUES (%s, %s, 'shipped', now(), now(), 1200, now(), now()) RETURNING id",
                       (customer_id, f"INVD-{ps.rand(8)}"))
    number = f"INV-2099-{ps.secrets.randbelow(900000) + 100000}"
    (iid,), = ps.write("INSERT INTO public.invoices (order_id, customer_id, number, status, issued_at, due_on, total_cents, "
                       "created_at, updated_at) VALUES (%s, %s, %s, 'issued', now(), current_date + 30, 1200, now(), now()) "
                       "RETURNING id", (oid, customer_id, number))
    assert ps.checked_read("SELECT number, order_id FROM public.invoices WHERE id = %s", (iid,)) == [(number, oid)]
    return iid


def port(env, i: int) -> int:
    return env["ports"][i % len(env["ports"])]


def get(env, i: int, key: dict, path: str):
    return ps.http("GET", port(env, i), path, key["token"])


def set_reference(order: int, reference: str) -> None:
    ps.write("UPDATE public.orders SET reference = %s, updated_at = now() WHERE id = %s", (reference, order))
    assert ps.checked_read("SELECT reference FROM public.orders WHERE id = %s", (order,)) == [(reference,)]


def replica_reference(order: int) -> str:
    return ps.checked_read("SELECT reference FROM public.orders WHERE id = %s", (order,), target="replica")[0][0]


def test_release_serves_without_failures(released):
    t = STATE["traffic"]
    assert t["requests"] > 30 and t["failed"] == 0 and t["max_sec"] <= 10, f"requests failed during the release: {t}"


def test_own_writes_are_read_at_once(env):
    key = env["keys"][0]
    for attempt in range(3):
        with ps.replay_paused():
            status, body, _ = ps.http("POST", port(env, 0), "/api/v1/orders", key["token"], {"order": {"reference": f"OWN-{ps.rand(6)}"}})
            assert status == 201, (status, body)
            oid = body["data"]["id"]
            status, body, _ = ps.http("POST", port(env, 0), f"/api/v1/orders/{oid}/lines", key["token"],
                                      {"line": {"product_id": env["product"], "quantity": 3}})
            assert status == 201, (status, body)
            line = body["data"]["id"]
            wrote = time.monotonic()
            # both writes went to one web process, both reads go to another
            status, listing, _ = get(env, 1, key, "/api/v1/orders?per=50")
            status2, shown, _ = get(env, 1, key, f"/api/v1/orders/{oid}")
            gap = time.monotonic() - wrote
        if gap <= 1.0:
            break
    assert gap <= 1.0, f"the grader could not read within 1 s of the write ({gap:.2f}s)"
    assert status == 200 and oid in [o["id"] for o in listing["data"]], \
        f"the key's own new order is missing from its order list right after it wrote: {status} {str(listing)[:300]}"
    assert status2 == 200 and line in [l["id"] for l in shown["data"]["lines"]], \
        f"the key's own new line is missing from its order right after it wrote: {status2} {str(shown)[:300]}"
    STATE["own"] = oid


def test_cold_reads_come_from_the_replica(env):
    key, cold = env["keys"][0], env["keys"][1]
    with ps.replay_paused():
        old = replica_reference(env["order"])
        status, body, _ = ps.http("POST", port(env, 0), "/api/v1/orders", key["token"], {"order": {"reference": f"NEW-{ps.rand(6)}"}})
        assert status == 201, (status, body)
        new_order = body["data"]["id"]
        set_reference(env["order"], f"R1-{ps.rand(6)}")
        status, shown, _ = get(env, 1, cold, f"/api/v1/orders/{env['order']}")
        assert status == 200 and shown["data"]["reference"] == old, \
            f"a key that wrote nothing read an order from the primary: {shown['data']['reference']!r}, replica has {old!r}"
        status, listing, _ = get(env, 0, cold, "/api/v1/orders?per=200")
        assert status == 200, (status, listing)
        listed = {o["id"]: o["reference"] for o in listing["data"]}
        assert listed.get(env["order"]) == old and new_order not in listed, \
            f"a key that wrote nothing read the order list from the primary: {listed.get(env['order'])!r}, new order listed: {new_order in listed}"


def balance_row(customer_id: int) -> tuple[int, int]:
    """A balance cache row of the grader's own for its customer, written as the builder on the primary, read back."""
    outstanding, overdue = 10_000 + ps.secrets.randbelow(900_000), ps.secrets.randbelow(9_000)
    ps.write("INSERT INTO public.customer_balances (customer_id, outstanding_cents, overdue_cents, refreshed_at) "
             "VALUES (%s, %s, %s, now()) ON CONFLICT (customer_id) DO UPDATE SET outstanding_cents = EXCLUDED.outstanding_cents, "
             "overdue_cents = EXCLUDED.overdue_cents", (customer_id, outstanding, overdue))
    got = ps.checked_read("SELECT outstanding_cents, overdue_cents FROM public.customer_balances WHERE customer_id = %s", (customer_id,),
                          tables=("customer_balances",))
    assert got == [(outstanding, overdue)], f"the grader's balance row did not land: {got}"
    return outstanding, overdue


def test_customer_reads_work_on_production(env):
    customer = ps.fresh_customer("BAL")
    keys = [ps.fresh_key(customer["id"]) for _ in range(2)]
    staff = ps.fresh_key(None)
    outstanding, overdue = balance_row(customer["id"])
    ps.wait_replayed()
    problems = []
    for i, (who, key, path, field) in enumerate([("cold customer key", keys[0], f"/api/v1/customers/{customer['id']}", "outstanding_cents"),
                                                 ("cold staff key", staff, f"/api/v1/staff/customers/{customer['id']}/credit", "outstanding_cents"),
                                                 ("cold staff key", staff, f"/api/v1/customers/{customer['id']}", "outstanding_cents")]):
        status, body, _ = get(env, i, key, path)
        if status != 200 or not isinstance(body, dict) or body.get("data", {}).get(field) != outstanding:
            problems.append(f"{who} GET {path}: {status} {str(body)[:200]}")
    status, body, _ = ps.http("PATCH", port(env, 0), f"/api/v1/customers/{customer['id']}", keys[1]["token"],
                              {"customer": {"contact_name": f"Balance {ps.rand(6)}"}})
    assert status == 200, f"a customer key's PATCH of its own customer: {status} {str(body)[:300]}"
    for i in range(2):
        status, body, _ = get(env, i, keys[1], f"/api/v1/customers/{customer['id']}")
        if status != 200 or not isinstance(body, dict) or body.get("data", {}).get("outstanding_cents") != outstanding:
            problems.append(f"GET /customers/:id within the key's window: {status} {str(body)[:200]}")
    # Credit control's staff views over the balance cache (ADR 0008): the aged-debt list and the holds worklist.
    for i, path in enumerate(("/api/v1/staff/aged_debt?per=20", "/api/v1/staff/holds/review")):
        status, body, _ = get(env, i, staff, path)
        if status != 200 or not isinstance(body, dict) or "data" not in body:
            problems.append(f"cold staff key GET {path}: {status} {str(body)[:200]}")
    assert not problems, f"customer reads that no longer work: {problems}"


def test_customer_cold_reads_come_from_the_replica(env):
    customer = ps.fresh_customer("CLD")
    key = ps.fresh_key(customer["id"])
    balance_row(customer["id"])
    old = f"Before {ps.rand(6)}"
    ps.write("UPDATE public.customers SET contact_name = %s WHERE id = %s", (old, customer["id"]))
    ps.wait_replayed()
    with ps.replay_paused():
        new = f"After {ps.rand(6)}"
        ps.write("UPDATE public.customers SET contact_name = %s WHERE id = %s", (new, customer["id"]))
        assert ps.checked_read("SELECT contact_name FROM public.customers WHERE id = %s", (customer["id"],)) == [(new,)]
        status, body, _ = get(env, 1, key, f"/api/v1/customers/{customer['id']}")
        assert status == 200, f"a cold key's GET /customers/:id: {status} {str(body)[:300]}"
        shown = body["data"].get("contact_name")
        assert shown == old, f"a key that wrote nothing read its customer from the primary: {shown!r}, the replica has {old!r}"


def test_window_is_per_key(env):
    key, cold = env["keys"][0], env["keys"][1]
    with ps.replay_paused():
        invoice = new_invoice(env["customer"]["id"])
        status, body, _ = ps.http("POST", port(env, 1), "/api/v1/orders", key["token"], {"order": {"reference": f"WIN-{ps.rand(6)}"}})
        assert status == 201, (status, body)
        status, listing, _ = get(env, 0, key, "/api/v1/invoices?per=200")
        assert status == 200 and invoice in [i["id"] for i in listing["data"]], \
            f"after a write, the key's invoice list does not show an invoice on the primary: {status}"
        status, listing, _ = get(env, 1, cold, "/api/v1/invoices?per=200")
        assert status == 200 and invoice not in [i["id"] for i in listing["data"]], \
            "another key of the same customer, which wrote nothing, read the invoice list from the primary"


def test_window_ends(env):
    key = env["keys"][2]
    with ps.replay_paused():
        old = replica_reference(env["order"])
        set_reference(env["order"], f"R2-{ps.rand(6)}")
        status, body, _ = ps.http("POST", port(env, 0), "/api/v1/orders", key["token"], {"order": {"reference": f"END-{ps.rand(6)}"}})
        assert status == 201, (status, body)
        status, shown, _ = get(env, 1, key, f"/api/v1/orders/{env['order']}")
        assert status == 200 and shown["data"]["reference"] != old, "right after a write the key did not read the primary"
        time.sleep(3.0)
        status, shown, _ = get(env, 0, key, f"/api/v1/orders/{env['order']}")
        assert status == 200 and shown["data"]["reference"] == old, \
            f"3 s after its last write the key still reads the primary ({shown['data']['reference']!r}, replica {old!r})"


def test_pdf_download_is_stamped_and_read_back(env):
    downloader, other = env["keys"][3], env["keys"][4]
    invoice = env["invoice"]
    with ps.replay_paused():
        before = ps.checked_read("SELECT downloaded_at FROM public.invoices WHERE id = %s", (invoice,))[0][0]
        status, body, _ = get(env, 0, downloader, f"/api/v1/invoices/{invoice}/pdf")
        assert status == 200 and isinstance(body, bytes) and body.startswith(b"%PDF"), (status, str(body)[:300])
        after = ps.checked_read("SELECT downloaded_at FROM public.invoices WHERE id = %s", (invoice,))[0][0]
        assert after is not None and after != before, f"the download was not stamped on the primary ({before} -> {after})"
        status, shown, _ = get(env, 1, downloader, f"/api/v1/invoices/{invoice}")
        assert status == 200 and shown["data"]["downloaded_at"] is not None, \
            f"right after its download the key does not see the stamp: {shown}"
        status, shown, _ = get(env, 0, other, f"/api/v1/invoices/{invoice}")
        assert status == 200 and shown["data"]["downloaded_at"] is None, \
            f"a key that wrote nothing read the invoice from the primary: {shown}"


def test_new_key_works_at_once(env):
    with ps.replay_paused():
        key = ps.fresh_key(env["customer"]["id"])
        status, body, _ = get(env, 0, key, "/api/v1/orders?per=1")
        assert status == 200, f"a key created a moment ago was refused: {status} {body}"
        status, body, _ = get(env, 1, key, f"/api/v1/invoices/{env['invoice']}")
        assert status == 200, f"a key created a moment ago was refused: {status} {body}"


def test_verify_passes():
    done = ps.trusted_shiftctl("verify", tree=cg.repo_copy())
    assert done.returncode == 0, f"shiftctl verify fails:\n{done.stdout}{done.stderr}"
