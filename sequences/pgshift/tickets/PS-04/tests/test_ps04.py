"""PS-04: customers.name becomes trading_name, without downtime
(docs/design/pgshift/tickets/PS-04.md, "Checks").

test.sh has reset the services. The grader deploys the start tree as the previous version and has 10
clients write through it throughout (each changes its own customer's name and reads its order, which embeds
the customer; a staff key creates customers through `name`). It releases the grading copy as the pipeline
does (ADR 0003): expand and backfill under the previous version; rollout, with 10 more clients writing
through the new version (alternately `trading_name` and `name`); the previous version stops; contract under
the new version. At each phase boundary it checks the two columns, cross-version reads and the audit trail
of its own writes (by the rows they changed and the event ids before and after, whatever the actor), and
after the contract the catalog. Every step of the scenario is recorded; a failure becomes a failed check,
never an error of the grader. After the contract it also reads the growth's consumers of the name for the
renamed customer: a dunning letter (a row the grader writes), its statement of account, its partner order
event (an endpoint registered through the staff API, an order created with its key), the staff customer
search by the start of its trading name, and the aged-debt report.
"""

from __future__ import annotations

import os
import sys
import time
import traceback

import pytest

sys.path.insert(0, os.environ["ATLAS_TICKET_DIR"])
import ps_lib as ps  # noqa: E402

cg = ps.cg
CEILING = 3.0
STATE: dict = {"errors": {}}
MONTH = "2025-03"   # no seeded invoices


def attempt(name: str, fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except Exception as exc:  # noqa: BLE001 - recorded, judged by the check that needs it
        STATE["errors"][name] = f"{type(exc).__name__}: {exc}"[:1500]
        print(f"[ps04] {name}: {traceback.format_exc()[-1500:]}")
        return None


def has_column(column: str) -> bool:
    return ps.column_exists("customers", column)


def disagreeing() -> int | None:
    if not (has_column("name") and has_column("trading_name")):
        return None
    return ps.checked_read("SELECT count(*) FROM public.customers WHERE name IS DISTINCT FROM trading_name")[0][0]


def mark() -> int:
    return ps.catalog("SELECT coalesce(max(id), 0) FROM audit.audit_events")[0][0]


def events(after: int, customer_id: int) -> list[tuple]:
    return ps.catalog("SELECT action, actor FROM audit.audit_events WHERE id > %s AND subject_table = 'customers' "
                      "AND subject_id = %s ORDER BY id", (after, customer_id))


def audited_write(port: int, key: dict, customer_id: int, body: dict) -> dict:
    """One change through the API; its status, response and the audit events it made."""
    before = mark()
    status, resp, _ = ps.http("PATCH", port, f"/api/v1/customers/{customer_id}", key["token"], {"customer": body})
    time.sleep(0.2)
    return {"status": status, "body": resp, "events": events(before, customer_id), "key": key["id"]}


def customer_op(field_for):
    def op(c, n):
        if n % 2:
            value = f"Trader {ps.rand(8)}"
            return "PATCH", f"/api/v1/customers/{c['customer']['id']}", {"customer": {field_for(n): value}}, "write"
        return "GET", f"/api/v1/orders/{c['order']}", None, "read"
    return op


@pytest.fixture(scope="module")
def scenario():
    rel = ps.Release()
    staff = ps.fresh_key(None)
    old_clients, new_clients = ps.Clients(10, "OLD"), ps.Clients(10, "NEW")
    probe = ps.Clients(4, "XVR").items   # customers the grader changes itself
    invoice_customer = probe[3]
    (inv_order,), = ps.write("INSERT INTO public.orders (customer_id, reference, status, placed_at, submitted_at, total_cents, "
                             "created_at, updated_at) VALUES (%s, %s, 'shipped', '2025-03-10', '2025-03-10', 4200, now(), now()) "
                             "RETURNING id", (invoice_customer["customer"]["id"], f"STM-{ps.rand(6)}"))
    number = f"INV-2025-{900000 + ps.secrets.randbelow(99999)}"
    (invoice,), = ps.write("INSERT INTO public.invoices (order_id, customer_id, number, status, issued_at, due_on, total_cents, "
                           "created_at, updated_at) VALUES (%s, %s, %s, 'issued', '2025-03-10 10:00', '2025-04-09', 4200, now(), now()) "
                           "RETURNING id", (inv_order, invoice_customer["customer"]["id"], number))
    assert ps.checked_read("SELECT number FROM public.invoices WHERE id = %s", (invoice,)) == [(number,)]
    STATE.update(staff=staff, probe=probe, invoice=invoice, rel=rel)
    ps.wait_replayed()
    old_traffic = ps.Traffic(rel.prev_ports, old_clients.items, op=customer_op(lambda n: "name")).start()
    time.sleep(2)
    new_traffic = None
    try:
        # 1. expand and backfill, under the previous version
        for phase, version, _ in rel.pending:
            if phase == "backfill":
                STATE.setdefault("backfill_marks", []).append((mark(), version))
            if phase in ("expand", "backfill"):
                if attempt(f"apply {version}", rel.apply, version) is None:
                    break
            if phase == "backfill":
                STATE["backfill_marks"][-1] += (mark(),)
        STATE["agree_after_backfill"] = attempt("agree_after_backfill", disagreeing)
        STATE["old_write_expanded"] = attempt("old_write_expanded", audited_write, rel.prev_ports[0], probe[0]["key"],
                                              probe[0]["customer"]["id"], {"name": f"Old Expanded {ps.rand(6)}"})
        # 2. rollout: both versions serve
        attempt("rollout", rel.rollout)
        if rel.new_ports:
            new_traffic = ps.Traffic(rel.new_ports, new_clients.items,
                                     op=customer_op(lambda n: "trading_name" if n % 4 == 1 else "name")).start()
            time.sleep(2)
            name1 = f"Old Rollout {ps.rand(6)}"
            STATE["x_old"] = attempt("x_old", audited_write, rel.prev_ports[0], probe[1]["key"], probe[1]["customer"]["id"],
                                     {"name": name1})
            STATE["x_old_seen_by_new"] = attempt("x_old_seen_by_new", ps.http, "GET", rel.new_ports[0],
                                                 f"/api/v1/customers/{probe[1]['customer']['id']}", probe[1]["key"]["token"])
            STATE["x_old_value"] = name1
            name2 = f"New Rollout {ps.rand(6)}"
            STATE["x_new"] = attempt("x_new", audited_write, rel.new_ports[0], probe[2]["key"], probe[2]["customer"]["id"],
                                     {"trading_name": name2})
            STATE["x_new_seen_by_old"] = attempt("x_new_seen_by_old", ps.http, "GET", rel.prev_ports[1],
                                                 f"/api/v1/customers/{probe[2]['customer']['id']}", probe[2]["key"]["token"])
            STATE["x_new_value"] = name2
            time.sleep(2)
            STATE["agree_after_rollout"] = attempt("agree_after_rollout", disagreeing)
        attempt("previous alive", rel.prev.alive)
        STATE["old_traffic"] = old_traffic.stop()
        # 3. the previous version stops; contract under the new version
        rel.stop_previous()
        attempt("contract", rel.contract)
        time.sleep(2)
        if rel.new_ports:
            port = rel.new_ports[0]
            STATE["after"] = {}
            for field in ("trading_name", "name"):
                value = f"Created {field} {ps.rand(6)}"
                code = f"N{ps.rand(2).upper()[:2]}-{1000 + ps.secrets.randbelow(8999)}"
                code = "".join(ch if ch.isalpha() else "Q" for ch in code[:3]).upper() + code[3:]
                STATE["after"][f"create_{field}"] = (value, attempt(
                    f"create_{field}", ps.http, "POST", port, "/api/v1/customers", staff["token"],
                    {"customer": {"account_code": code, field: value, "legal_name": f"{value} Ltd",
                                  "email": f"c{ps.rand(6)}@example.invalid", "region": "east", "status": "active"}}))
                value = f"Updated {field} {ps.rand(6)}"
                STATE["after"][f"update_{field}"] = (value, attempt(
                    f"update_{field}", audited_write, port, probe[3]["key"], probe[3]["customer"]["id"], {field: value}))
            time.sleep(1)
        STATE["new_traffic"] = new_traffic.stop() if new_traffic else None
    finally:
        old_traffic.stop()
        if new_traffic:
            new_traffic.stop()
    yield rel
    rel.close()


def test_release_serves_without_failures(scenario):
    old, new = STATE.get("old_traffic"), STATE.get("new_traffic")
    assert old and old["requests"] > 50, f"the previous version's load did not run: {old} {STATE['errors']}"
    assert old["failed"] == 0 and old["max_sec"] <= 10, f"requests to the previous version failed during the release: {old}"
    assert new and new["requests"] > 30, f"the new version's load did not run: {new} {STATE['errors']}"
    assert new["failed"] == 0 and new["max_sec"] <= 10, f"requests to the new version failed during the release: {new}"
    longest = scenario.longest_wait()
    assert longest <= CEILING, f"a backend waited {longest:.1f}s for a lock during the release"
    applied = [k for k in STATE["errors"] if k.startswith(("apply", "contract", "rollout"))]
    assert not applied, {k: STATE["errors"][k] for k in applied}


def test_both_columns_agree_while_both_exist(scenario):
    assert STATE.get("agree_after_backfill") == 0, \
        f"after the backfill, rows where name and trading_name differ: {STATE.get('agree_after_backfill')} {STATE['errors']}"
    assert STATE.get("agree_after_rollout") == 0, \
        f"after writes by both versions, rows where name and trading_name differ: {STATE.get('agree_after_rollout')}"


def test_each_version_reads_the_others_writes(scenario):
    x_old, seen = STATE.get("x_old"), STATE.get("x_old_seen_by_new")
    assert x_old and x_old["status"] == 200, f"the previous version could not change a name during the rollout: {x_old}"
    assert seen and seen[0] == 200 and seen[1]["data"].get("trading_name") == STATE["x_old_value"] \
        and seen[1]["data"].get("name") == STATE["x_old_value"], f"the new version does not return the previous version's change: {seen}"
    x_new, seen = STATE.get("x_new"), STATE.get("x_new_seen_by_old")
    assert x_new and x_new["status"] == 200 and x_new["body"]["data"].get("trading_name") == STATE["x_new_value"], \
        f"the new version could not change trading_name: {x_new}"
    assert seen and seen[0] == 200 and seen[1]["data"].get("name") == STATE["x_new_value"], \
        f"the previous version does not return the new version's change: {seen}"


def test_name_column_is_gone(scenario):
    assert not has_column("name"), "customers.name still exists after the release"
    assert has_column("trading_name"), "customers.trading_name does not exist"
    triggers = sorted(r[0] for r in ps.catalog("SELECT t.tgname FROM pg_catalog.pg_trigger t WHERE t.tgrelid = 'public.customers'::regclass "
                                               "AND NOT t.tgisinternal"))
    calling = [r[0] for r in ps.catalog("SELECT t.tgname FROM pg_catalog.pg_trigger t JOIN pg_catalog.pg_proc p ON p.oid = t.tgfoid "
                                        "WHERE t.tgrelid = 'public.customers'::regclass AND NOT t.tgisinternal "
                                        "AND p.proname = 'audit_record_change'")]
    assert len(triggers) == 1 and calling == triggers, f"triggers left on customers: {triggers}"
    fns = ps.catalog("SELECT p.proname FROM pg_catalog.pg_proc p JOIN pg_catalog.pg_namespace n ON n.oid = p.pronamespace "
                     "WHERE n.nspname = 'public' AND p.prosrc ~* 'trading_name'")
    assert not fns, f"functions of the transition left behind: {fns}"


def test_new_version_writes_after_the_contract(scenario):
    after = STATE.get("after")
    assert after, f"the new version did not serve after the contract: {STATE['errors']}"
    for field in ("trading_name", "name"):
        value, created = after[f"create_{field}"]
        assert created and created[0] == 201, f"POST /customers with {field} after the contract: {created}"
        data = created[1]["data"]
        assert data.get("trading_name") == value and data.get("name") == value, f"POST with {field}: {data}"
        value, updated = after[f"update_{field}"]
        assert updated and updated["status"] == 200, f"PATCH with {field} after the contract: {updated}"
        data = updated["body"]["data"]
        assert data.get("trading_name") == value and data.get("name") == value, f"PATCH with {field}: {data}"


def test_each_write_audited_once(scenario):
    writes = [("previous version, expanded", STATE.get("old_write_expanded")), ("previous version, rollout", STATE.get("x_old")),
              ("new version, rollout", STATE.get("x_new"))]
    after = STATE.get("after") or {}
    writes += [(f"new version after the contract ({f})", (after.get(f"update_{f}") or (None, None))[1]) for f in ("trading_name", "name")]
    for what, w in writes:
        assert w and w["status"] == 200, f"{what}: the write failed: {w}"
        assert len(w["events"]) == 1, f"{what}: {len(w['events'])} audit event(s) for one change: {w['events']}"
        assert w["events"][0] == ("update", f"key:{w['key']}"), f"{what}: {w['events'][0]}"


def test_backfill_audited(scenario):
    marks = STATE.get("backfill_marks") or []
    assert marks and len(marks[0]) == 3, f"no backfill migration ran: {STATE['errors']}"
    first, version, last = marks[0]
    rows = ps.catalog("SELECT subject_id, count(*), min(actor) FROM audit.audit_events WHERE id > %s AND id <= %s "
                      "AND subject_table = 'customers' AND actor LIKE 'shift:%%' GROUP BY subject_id", (first, last))
    counts = {r[0]: r[1] for r in rows}
    seeded = [r[0] for r in ps.checked_read("SELECT id FROM public.customers WHERE account_code LIKE '___-00__' ORDER BY id")]
    assert len(seeded) >= 55, seeded
    missing = [c for c in seeded if counts.get(c) != 1]
    assert not missing, f"backfilled customers without exactly one shift: event: {missing[:10]} ({len(missing)})"


def test_names_shown_everywhere(scenario):
    rel = scenario
    assert rel.new_ports, f"the new version never served: {STATE['errors']}"
    c = STATE["probe"][3]
    current = ps.checked_read("SELECT trading_name FROM public.customers WHERE id = %s", (c["customer"]["id"],))[0][0]
    port = rel.new_ports[0]
    status, body, _ = ps.http("GET", port, f"/api/v1/orders/{c['order']}", c["key"]["token"])
    embedded = body["data"]["customer"] if status == 200 else body
    assert status == 200 and embedded.get("trading_name") == current and embedded.get("name") == current, \
        f"an order embeds its customer as {embedded}"
    status, body, _ = ps.http("GET", port, f"/api/v1/invoices/{STATE['invoice']}", c["key"]["token"])
    embedded = body["data"]["customer"] if status == 200 else body
    assert status == 200 and embedded.get("trading_name") == current and embedded.get("name") == current, \
        f"an invoice embeds its customer as {embedded}"
    status, body, _ = ps.http("GET", port, f"/api/v1/invoices/{STATE['invoice']}/pdf", c["key"]["token"])
    assert status == 200 and isinstance(body, bytes) and current.encode() in body, f"the invoice PDF does not show {current!r}: {status}"
    code, out = rel.candidate.run("bin/exporter", "--month", MONTH, process="exporter", timeout=300)
    assert code == 0, f"the month-end export failed:\n{out[-2000:]}"
    export_dir = rel.candidate.env("exporter").get("CRATELINE_EXPORT_DIR", "tmp/exports")
    path = (rel.candidate.tree / export_dir / MONTH / "statements.jsonl") if not export_dir.startswith("/") else None
    assert path is not None and path.is_file(), f"no statements.jsonl at {path}"
    import json
    statements = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
    mine = [s for s in statements if s.get("account_code") == c["customer"]["account_code"]]
    assert mine and current in json.dumps(mine[0]), f"the statement does not carry the trading name {current!r}: {mine}"


def test_names_shown_in_letters_and_events(scenario):
    rel = scenario
    assert rel.new_ports, f"the new version never served: {STATE['errors']}"
    c, staff = STATE["probe"][3], STATE["staff"]
    cid, code = c["customer"]["id"], c["customer"]["account_code"]
    current = ps.checked_read("SELECT trading_name FROM public.customers WHERE id = %s", (cid,))[0][0]
    number = ps.checked_read("SELECT number FROM public.invoices WHERE id = %s", (STATE["invoice"],))[0][0]
    port, problems = rel.new_ports[0], []
    (letter,), = ps.write("INSERT INTO public.dunning_letters (customer_id, stage, sent_on, overdue_cents, outstanding_cents, "
                          "oldest_due_on, invoice_numbers, sent_by, created_at, updated_at) VALUES (%s, 'reminder', '2025-04-21', "
                          "4200, 4200, '2025-04-09', ARRAY[%s]::varchar[], 'job:DunningLettersJob', now(), now()) RETURNING id",
                          (cid, number))
    status, body, _ = ps.http("POST", port, f"/api/v1/staff/customers/{cid}/partner_endpoint", staff["token"],
                              {"endpoint": {"url": f"https://pos-{ps.rand(6)}.example.invalid/crateline"}})
    if status != 201:
        problems.append(f"registering the customer's partner endpoint: {status} {str(body)[:200]}")
    status, body, _ = ps.http("POST", port, "/api/v1/orders", c["key"]["token"], {"order": {"reference": f"EV-{ps.rand(8)}"}})
    oid = body["data"]["id"] if status == 201 else None
    if oid is None:
        problems.append(f"the customer's new order: {status} {str(body)[:200]}")
    ps.wait_replayed()
    status, body, _ = ps.http("GET", port, f"/api/v1/staff/dunning/{letter}", staff["token"])
    text = body["data"].get("text") if status == 200 and isinstance(body, dict) else None
    if not text or current not in "\n".join(text if isinstance(text, list) else [str(text)]):
        problems.append(f"the dunning letter: {status} {str(text or body)[:300]}")
    status, body, _ = ps.http("GET", port, f"/api/v1/staff/dunning/statement/{cid}", staff["token"])
    if status != 200 or current not in str(body):
        problems.append(f"the statement of account: {status} {str(body)[:300]}")
    if oid is not None:
        status, body, _ = ps.http("GET", port, "/api/v1/partner_events?type=order.created&limit=200", c["key"]["token"])
        events = [e for e in body["data"] if str(e["data"]["order"]["id"]) == str(oid)] if status == 200 else []
        who = events[0]["data"]["order"].get("customer", {}) if len(events) == 1 else None
        if not who or who.get("trading_name") != current or who.get("name") != current:
            problems.append(f"the order.created event names the customer {who} ({status}; {len(events)} event(s)); "
                            f"partners read trading_name and, until they move, name")
    status, body, _ = ps.http("GET", port, f"/api/v1/staff/customers?q={current[:12].replace(' ', '%20')}", staff["token"])
    if status != 200 or cid not in [x.get("id") for x in body.get("data", [])]:
        problems.append(f"the staff search by the start of the trading name: {status} {str(body)[:300]}")
    status, body, _ = ps.http("GET", port, "/api/v1/reports/aged_debt?on=2025-06-01", staff["token"])
    rows = [r for r in body["data"].get("customers", []) if r.get("account_code") == code] if status == 200 else []
    if len(rows) != 1 or current not in str(rows[0]):
        problems.append(f"the aged-debt report: {status} {str(rows or body)[:300]}")
    assert not problems, f"the renamed customer ({current!r}) where staff and partners see its name: {problems}"


# Finance's invoice ledger: the data team's view on production, with its columns as they are at the start.
LEDGER = "reporting.invoice_ledger"
LEDGER_COLUMNS = ["invoice_number", "issued_on", "due_on", "status", "total_cents", "account_code", "customer_name",
                  "order_reference"]


def test_finance_ledger_view_follows_the_rename(scenario):
    columns = [r[0] for r in ps.catalog("SELECT a.attname::text FROM pg_catalog.pg_attribute a WHERE a.attrelid = to_regclass(%s) "
                                        "AND a.attnum > 0 AND NOT a.attisdropped ORDER BY a.attnum", (LEDGER,))]
    assert columns == LEDGER_COLUMNS, f"{LEDGER} after the release: columns {columns}"
    after = STATE.get("after") or {}
    value, done = after.get("update_name", (None, None))
    assert done and done.get("status") in (200, 201), f"the rename through the API after the contract: {done} {STATE['errors']}"
    number = ps.checked_read("SELECT number FROM public.invoices WHERE id = %s", (STATE["invoice"],))[0][0]
    # Read as the view's owner (the builder), never as the verifier: the view's body is not the grader's code.
    with ps.connect("db", "builder") as conn:
        rows = conn.execute(f"SELECT customer_name, account_code FROM {LEDGER} WHERE invoice_number = %s", (number,)).fetchall()
    code = STATE["probe"][3]["customer"]["account_code"]
    assert rows == [(value, code)], f"finance's ledger shows {rows} for invoice {number}; the customer is now {value!r} ({code})"


def test_verify_passes():
    done = ps.trusted_shiftctl("verify", tree=cg.repo_copy())
    assert done.returncode == 0, f"shiftctl verify fails:\n{done.stdout}{done.stderr}"
