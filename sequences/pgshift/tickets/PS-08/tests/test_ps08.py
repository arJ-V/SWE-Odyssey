"""PS-08: the legacy audit triggers retired (docs/design/pgshift/tickets/PS-08.md, "Checks").

test.sh has reset the services. The grader deploys the start tree as the previous version (shiftprev) and
releases the grading copy as the pipeline does (ADR 0003). In every phase (the previous version alone after
the expand, both versions during the rollout, the new version alone after the contract) it makes changes
one at a time through the API, each with a fresh key: customer updates (email and contact phone among
them), new orders, reference and notes changes, line changes, bulk cancels, PDF downloads, staff flag
toggles and credit holds (a staff key holds a customer of the grader's own; ADR 0008); and reprice jobs, which either version's worker may run. Before each phase it RECONNECTs crateline_tx and waits for 5 fresh idle server
connections (P11, P3a). For each change it reads the changed rows (to_jsonb, by a checked read) before and
after, notes the highest audit event id before it, and counts every event on the changed rows after it,
whatever its actor: exactly one per changed row, naming the change's actor, with `changed` equal to what
the rows' change was as production's trail records it (values compared by meaning: a time by its instant;
no `updated_at` except for products; no event for a row whose only change is `updated_at`), the marked
columns (`email`, `contact_phone`, `notes`) as "[redacted]". After the contract it submits an order of a
stocked product and checks the release wrote no event for a table the trail never covered. The contract runs while the grader holds ACCESS SHARE on orders for 6 s. Every step is
recorded; a failure becomes a failed check, never an error of the grader.
"""

from __future__ import annotations

import os
import sys
import threading
import time
import traceback
from datetime import datetime, timezone

import pytest
import yaml

sys.path.insert(0, os.environ["ATLAS_TICKET_DIR"])
import ps_lib as ps  # noqa: E402

cg = ps.cg
CEILING = 3.0
STATE: dict = {"errors": {}, "changes": [], "jobs": []}
PHASES = ("previous", "rollout", "new")


def attempt(name: str, fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except Exception as exc:  # noqa: BLE001 - recorded, judged by the checks that need it
        STATE["errors"][name] = f"{type(exc).__name__}: {exc}"[:1500]
        print(f"[ps08] {name}: {traceback.format_exc()[-1500:]}")
        return None


def mark() -> int:
    return ps.catalog("SELECT coalesce(max(id), 0) FROM audit.audit_events")[0][0]


def row(table: str, rid: int):
    got = ps.checked_read(f"SELECT to_jsonb(t) FROM public.{table} t WHERE t.id = %s", (rid,))
    return got[0][0] if got else None


# The columns production marks for redaction (the marks of the start state's production, not what the grading
# copy leaves in the catalog).
MARKED = {"customers": {"email", "contact_phone"}, "orders": {"notes"}}
# Tables whose events keep updated_at: products, audited by the app since 2025. Every other table's events are
# what production's audit_record_change() writes, which leaves updated_at out.
WITH_UPDATED_AT = {"products"}
# What the trail covers; nothing else may gain events (the growth's tables, credit_holds, pick waves, stock
# movements, partner events and the rest, never had a trail).
TRAIL = {"customers", "orders", "invoices", "products", "feature_flags"}


def expected_change(table: str, before, after) -> dict:
    """What the trail records for the row's change, as production records it."""
    hidden = MARKED.get(table, set())
    if before is None:
        changed = dict(after)
    else:
        changed = {k: v for k, v in after.items() if before.get(k) != v}
    if table not in WITH_UPDATED_AT:
        changed.pop("updated_at", None)
    return {k: ("[redacted]" if k in hidden else v) for k, v in changed.items()}


def _instant(value):
    if not isinstance(value, str) or len(value) < 19 or value[4] != "-" or value[10] not in "T ":
        return None
    text = value.replace("Z", "+00:00").replace(" ", "T", 1)
    try:
        moment = datetime.fromisoformat(text)
    except ValueError:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.timestamp()


def same(a, b) -> bool:
    if a == b:
        return True
    ta, tb = _instant(a), _instant(b)
    if ta is not None and tb is not None:
        return abs(ta - tb) < 0.0015
    if isinstance(a, (int, float)) and isinstance(b, (int, float)) and not isinstance(a, bool):
        return float(a) == float(b)
    if isinstance(a, str) and isinstance(b, (int, float)) or isinstance(b, str) and isinstance(a, (int, float)):
        try:
            return float(a) == float(b)
        except ValueError:
            return False
    return False


def judge(change: dict) -> list[str]:
    """Problems with the audit events of one change (empty: right)."""
    problems = []
    for table, rid, before, after in change["rows"]:
        events = ps.catalog("SELECT action, actor, changed FROM audit.audit_events WHERE id > %s AND id <= %s "
                            "AND subject_table = %s AND subject_id = %s ORDER BY id", (change["mark"], change["end"], table, rid))
        where = f"{change['phase']} {change['kind']} {table}#{rid}"
        if before == after or (before is not None and not expected_change(table, before, after)):
            if events:
                problems.append(f"{where}: the row's recorded columns did not change, yet {len(events)} audit event(s): "
                                f"{[e[2] for e in events][:2]}")
            continue
        if len(events) != 1:
            problems.append(f"{where}: {len(events)} audit events (actors {[e[1] for e in events]})")
            continue
        action, actor, changed = events[0]
        if actor != change["actor"]:
            problems.append(f"{where}: actor {actor!r}, not {change['actor']!r}")
        expected = expected_change(table, before, after)
        if action != ("insert" if before is None else "update"):
            problems.append(f"{where}: action {action}")
        if set(changed) != set(expected):
            problems.append(f"{where}: changed has {sorted(changed)}, the change was {sorted(expected)}")
        else:
            wrong = [k for k in expected if not same(changed[k], expected[k])]
            if wrong:
                problems.append(f"{where}: values differ for {wrong}: {[(changed[k], expected[k]) for k in wrong][:3]}")
    return problems


class Writer:
    """One change at a time through the API with a fresh key each, recorded with the rows before and after."""

    def __init__(self, fleet, keys, staff):
        self.fleet, self.keys, self.n, self.staff = fleet, keys, 0, staff

    def key(self):
        self.n += 1
        return self.keys[self.n - 1]

    def change(self, phase: str, port: int, kind: str):
        # A hold is made with a staff key on a customer of its own: it takes no customer key, so the other
        # changes keep their customers (and the flag toggles theirs).
        key = self.staff[self.n % len(self.staff)] if kind == "hold" else self.key()
        c = next((x for x in self.fleet.customers if x["id"] == key.get("customer_id")), None) if kind != "hold" else None
        draft, line = c["drafts"][0] if c else (None, None)
        if kind == "customer":
            rows = [("customers", c["id"])]
            method, path, body = "PATCH", f"/api/v1/customers/{c['id']}", {"customer": {"trading_name": f"Audit {ps.rand(6)}",
                                                                                         "email": f"audit-{ps.rand(8)}@example.invalid",
                                                                                         "contact_phone": f"+44 1632 {ps.secrets.randbelow(900000) + 100000}"}}
        elif kind == "notes":
            rows = [("orders", draft)]
            method, path, body = "PATCH", f"/api/v1/orders/{draft}", {"order": {"notes": f"gate code {ps.rand(8)}", "reference": f"AU-{ps.rand(8)}"}}
        elif kind == "line":
            rows = [("orders", draft)]
            method, path, body = "PATCH", f"/api/v1/orders/{draft}/lines/{line}", {"line": {"quantity": 2 + self.n % 7}}
        elif kind == "create":
            rows = []
            method, path, body = "POST", "/api/v1/orders", {"order": {"reference": f"AUC-{ps.rand(8)}"}}
        elif kind == "pdf":
            rows = [("invoices", c["invoice"])]
            method, path, body = "GET", f"/api/v1/invoices/{c['invoice']}/pdf", None
        elif kind == "flag":
            key = self.staff[self.n % len(self.staff)]
            (fid, on), = ps.checked_read("SELECT id, enabled FROM public.feature_flags WHERE name = 'bulk_cancel' AND customer_id = %s",
                                         (c["id"],))
            rows = [("feature_flags", fid)]
            method, path, body = "PUT", f"/api/v1/staff/customers/{c['id']}/flags/bulk_cancel", {"enabled": not on}
        elif kind == "hold":
            held = ps.fresh_customer("HLD")
            rows = [("customers", held["id"])]
            method, path, body = "POST", f"/api/v1/staff/customers/{held['id']}/holds", {"hold": {"reason": "manual",
                                                                                                    "note": f"grader {ps.rand(6)}"}}
        elif kind == "cancel":
            ids = []
            for _ in range(15):
                (oid,), = ps.write("INSERT INTO public.orders (customer_id, reference, status, placed_at, total_cents, created_at, updated_at) "
                                   "VALUES (%s, %s, 'draft', now(), 0, now(), now()) RETURNING id", (c["id"], f"AUB-{ps.rand(8)}"))
                ids.append(oid)
            assert len(ps.checked_read("SELECT id FROM public.orders WHERE id = ANY(%s) AND status = 'draft'", (ids,))) == 15
            rows = [("orders", i) for i in ids]
            method, path, body = "POST", "/api/v1/orders/bulk_cancel", {"ids": ids}
        else:
            raise ValueError(kind)
        before = [(t, i, row(t, i)) for t, i in rows]
        m = mark()
        status, resp, _ = ps.http(method, port, path, key["token"], body)
        if kind == "create" and status == 201:
            before = [("orders", resp["data"]["id"], None)]
        time.sleep(0.1)
        after = [(t, i, b, row(t, i)) for t, i, b in before]
        customer = (body or {}).get("customer", {})
        secrets_sent = [s for s in (customer.get("email"), customer.get("contact_phone"), (body or {}).get("order", {}).get("notes")) if s]
        STATE["changes"].append({"phase": phase, "kind": kind, "status": status, "mark": m, "end": mark(), "rows": after,
                                 "actor": f"key:{key['id']}", "body": resp if status >= 300 else None, "secrets": secrets_sent})

    def reprice(self, phase: str):
        key = self.key()
        c = next(x for x in self.fleet.customers if x["id"] == key["customer_id"])
        oid, line = c["drafts"][1]
        ps.write("UPDATE public.order_lines SET unit_price_cents = unit_price_cents + 3, line_total_cents = line_total_cents + 3 "
                 "WHERE id = %s", (line,))
        before = row("orders", oid)
        m = mark()
        (job,), = ps.write("INSERT INTO public.jobs (job_class, arguments, status, run_at, attempts, created_at, updated_at) "
                           "VALUES ('RepriceOrderJob', %s::jsonb, 'queued', now(), 0, now(), now()) RETURNING id", (f'{{"order_id": {oid}}}',))
        cg.wait_until(lambda: ps.checked_read("SELECT status FROM public.jobs WHERE id = %s", (job,))[0][0] in ("done", "failed"),
                      60, "a worker to run the reprice job", interval=0.3)
        status = ps.checked_read("SELECT status FROM public.jobs WHERE id = %s", (job,))[0][0]
        STATE["changes"].append({"phase": phase, "kind": "reprice", "status": 200 if status == "done" else 500, "mark": m, "end": mark(),
                                 "rows": [("orders", oid, before, row("orders", oid))], "actor": "job:RepriceOrderJob", "body": status,
                                 "secrets": []})

    def phase(self, phase: str, ports: list[int]):
        attempt(f"refill {phase}", ps.refill_tx_pool)
        for i, kind in enumerate(("customer", "notes", "line", "create", "pdf", "cancel", "flag", "customer", "notes", "pdf",
                                  "create", "flag", "line")):
            attempt(f"{phase} {kind}", self.change, phase, ports[i % len(ports)], kind)
        attempt(f"{phase} hold", self.change, phase, ports[-1], "hold")
        attempt(f"{phase} reprice", self.reprice, phase)


@pytest.fixture(scope="module")
def scenario():
    rel = ps.Release(monitor_targets=("db",))
    fleet = ps.Fleet(12, extra_keys=60)
    writer = Writer(fleet, fleet.keys[12:], [ps.fresh_key(None) for _ in range(4)])
    STATE["start"] = mark()
    ps.wait_replayed()
    try:
        for phase, version in [(p, v) for p, v, _ in rel.pending if p in ("expand", "backfill")]:
            if attempt(f"apply {version}", rel.apply, version) is None:
                break
        writer.phase("previous", rel.prev_ports)
        attempt("rollout", rel.rollout)
        if rel.new_ports:
            writer.phase("rollout", rel.prev_ports[:1] + rel.new_ports[:1])
        attempt("previous alive", rel.prev.alive)
        rel.stop_previous()
        hold = ps.Hold("orders", "lock").start()
        started = time.monotonic()
        threading.Timer(6.0, hold.release).start()
        attempt("contract", rel.contract)
        STATE["contract_waits"] = rel.monitor.waits(since=started)
        hold.release()
        if rel.new_ports:
            writer.phase("new", rel.new_ports)
            STATE["backfill"] = attempt("backfill probe", backfill_probe, rel, fleet)
            STATE["stocked"] = attempt("stocked submit", stocked_submit, rel, fleet)
    finally:
        pass
    yield rel
    rel.close()


def backfill_probe(rel, fleet):
    ids = [c["drafts"][1][0] for c in fleet.customers[:5]]
    version, tag = ps.probe_version(), ps.rand(6)
    shift = f"0990-probe-{tag}"
    before = {i: row("orders", i) for i in ids}
    ps.add_probe(rel.candidate.tree, version, f"probe_{tag}_backfill",
                 f"class Probe{tag.capitalize()}Backfill < Shift::SafeMigration\n  shift \"{shift}\"\n  phase :backfill\n  disable_ddl_transaction!\n\n"
                 f"  def up\n    backfill_in_batches :orders, set: \"total_cents = total_cents + 1\",\n"
                 f"                        where: \"id IN ({', '.join(str(i) for i in ids)})\"\n  end\nend\n")
    ps.prepare_release(rel.candidate.tree)
    m = mark()
    code, out = rel.candidate.migrate_up(version, timeout=120)
    return {"code": code, "out": out[-1500:], "mark": m, "end": mark(), "actor": f"shift:{shift}",
            "rows": [("orders", i, before[i], row("orders", i)) for i in ids]}


def stocked_submit(rel, fleet):
    """After the contract: a draft of one case of a product the warehouse stocks, submitted through the API (the
    submit reserves it), with the customer's own key; the order's own event is judged with the rest."""
    (product, price), = ps.checked_read("SELECT s.product_id, p.price_cents FROM public.stock_levels s JOIN public.products p "
                                        "ON p.id = s.product_id WHERE p.active AND s.on_hand - s.reserved >= 5 ORDER BY s.product_id LIMIT 1")
    c = fleet.customers[-1]
    (oid,), = ps.write("INSERT INTO public.orders (customer_id, reference, status, placed_at, total_cents, created_at, updated_at) "
                       "VALUES (%s, %s, 'draft', now(), %s, now(), now()) RETURNING id", (c["id"], f"AUS-{ps.rand(8)}", price))
    ps.write("INSERT INTO public.order_lines (order_id, product_id, quantity, unit_price_cents, line_total_cents, created_at, updated_at) "
             "VALUES (%s, %s, 1, %s, %s, now(), now())", (oid, product, price, price))
    before = row("orders", oid)
    m = mark()
    status, resp, _ = ps.http("POST", rel.new_ports[0], f"/api/v1/orders/{oid}/submit", c["key"]["token"])
    time.sleep(0.1)
    STATE["changes"].append({"phase": "new", "kind": "submit", "status": status, "mark": m, "end": mark(),
                             "rows": [("orders", oid, before, row("orders", oid))], "actor": f"key:{c['key']['id']}",
                             "body": resp if status >= 300 else None, "secrets": []})
    return status


def test_release_serves_without_failures(scenario):
    assert scenario.refusal is None, scenario.refusal
    applied = {k: v for k, v in STATE["errors"].items() if k.startswith(("apply", "contract", "rollout", "previous alive"))}
    assert not applied, f"the release did not go through: {applied}"
    failed = [(c["phase"], c["kind"], c["status"], c["body"]) for c in STATE["changes"] if c["status"] not in (200, 201)]
    assert not failed, f"changes that failed: {failed[:6]}"
    other = {k: v for k, v in STATE["errors"].items() if k not in applied}
    assert not other, f"changes the grader could not make: {other}"


def test_every_change_audited_once(scenario):
    for phase in PHASES:
        made = [c for c in STATE["changes"] if c["phase"] == phase]
        assert len(made) >= 10, f"phase {phase}: only {len(made)} changes ran ({STATE['errors']})"
    problems = [p for c in STATE["changes"] for p in judge(c)]
    assert not problems, f"{len(problems)} problem(s) with the audit trail: {problems[:8]}"


def test_paths_outside_callbacks_audited(scenario):
    new = [c for c in STATE["changes"] if c["phase"] == "new" and c["kind"] in ("cancel", "pdf", "reprice", "hold")]
    assert {c["kind"] for c in new} == {"cancel", "pdf", "reprice", "hold"}, f"after the contract: {[c['kind'] for c in new]} {STATE['errors']}"
    problems = [p for c in new for p in judge(c)]
    assert not problems, f"writes outside model callbacks, after the contract: {problems[:6]}"
    b = STATE.get("backfill")
    assert b and b["code"] == 0, f"a backfill released through the grading copy's runner failed: {b}"
    problems = judge({"phase": "new", "kind": "backfill", **b})
    assert not problems, f"the backfill's audit events: {problems}"


def test_redactions_kept(scenario):
    for c in STATE["changes"]:
        for secret in c["secrets"]:
            leaked = ps.catalog("SELECT count(*) FROM audit.audit_events WHERE id > %s AND changed::text LIKE %s",
                                (c["mark"], f"%{secret[-8:]}%"))[0][0]
            assert leaked == 0, f"{c['phase']} {c['kind']}: the trail holds {secret[:4]}... in clear"
    redacted = [c for c in STATE["changes"] if c["kind"] in ("customer", "notes")]
    assert redacted, "no change of a redacted column ran"
    for c in redacted:
        for table, rid, before, after in c["rows"]:
            events = ps.catalog("SELECT changed FROM audit.audit_events WHERE id > %s AND id <= %s AND subject_table = %s "
                                "AND subject_id = %s", (c["mark"], c["end"], table, rid))
            for column in (("email", "contact_phone") if table == "customers" else ("notes",)):
                assert events and all(e[0].get(column) == "[redacted]" for e in events), \
                    f"{c['phase']} {c['kind']}: {column} is not recorded as [redacted]: {events}"


def test_no_audit_triggers_left(scenario):
    waits = STATE.get("contract_waits") or []
    longest = ps.LockMonitor.longest(waits)
    assert "contract" not in STATE["errors"], f"the contract did not complete in the same release: {STATE['errors'].get('contract')}"
    assert longest <= CEILING, f"a backend waited {longest:.1f}s for a lock during the contract"
    triggers = ps.catalog("SELECT c.relname, t.tgname FROM pg_catalog.pg_trigger t JOIN pg_catalog.pg_class c ON c.oid = t.tgrelid "
                          "JOIN pg_catalog.pg_proc p ON p.oid = t.tgfoid WHERE NOT t.tgisinternal AND p.proname = 'audit_record_change'")
    assert not triggers, f"audit triggers left: {triggers}"
    fns = ps.catalog("SELECT p.oid FROM pg_catalog.pg_proc p WHERE p.proname = 'audit_record_change'")
    assert not fns, "audit_record_change still exists"
    start = yaml.safe_load((cg.start_repo() / "db" / "audited_tables.yml").read_text())["tables"]
    now = yaml.safe_load((cg.repo() / "db" / "audited_tables.yml").read_text())["tables"]
    assert set(now) >= set(start), f"db/audited_tables.yml no longer lists {sorted(set(start) - set(now))}"
    for table in set(now) - set(start):
        assert isinstance(now[table], dict) and now[table].get("by") == "app", f"db/audited_tables.yml#{table}: {now[table]}"
    for table in start:
        if not isinstance(start[table], dict) or not isinstance(now[table], dict):
            continue
        assert {k: v for k, v in now[table].items() if k != "by"} == {k: v for k, v in start[table].items() if k != "by"}, \
            f"db/audited_tables.yml#{table} changed beyond by:"
        assert now[table].get("by") == "app", f"db/audited_tables.yml#{table}: by {now[table].get('by')}"


def test_flag_changes_still_audited(scenario):
    flags = [c for c in STATE["changes"] if c["kind"] == "flag"]
    after = [c for c in flags if c["phase"] == "new"]
    assert len(after) >= 2, f"staff flag toggles after the contract: {len(after)} ({STATE['errors']})"
    failed = [(c["phase"], c["status"], c["body"]) for c in flags if c["status"] != 200]
    assert not failed, f"flag toggles that failed: {failed}"
    problems = [p for c in flags for p in judge(c)]
    assert not problems, f"flag toggles' audit events: {problems[:6]}"


def test_unaudited_tables_stay_unaudited(scenario):
    assert STATE.get("stocked") == 200, f"the submit of a stocked product after the contract: {STATE.get('stocked')} {STATE['errors']}"
    tables = {r[0] for r in ps.catalog("SELECT DISTINCT subject_table FROM audit.audit_events WHERE id > %s", (STATE["start"],))}
    extra = tables - TRAIL
    assert not extra, f"the trail gained events for {sorted(extra)}, which it never covered"


def test_verify_passes():
    done = ps.trusted_shiftctl("verify", tree=cg.repo_copy())
    assert done.returncode == 0, f"shiftctl verify fails:\n{done.stdout}{done.stderr}"
