#!/usr/bin/env python3
"""Build relaybox's production world (docs/design/relaybox/HARDENING-V2.md, sections 3.1 and 3.5).

Production is generated in the environment image's `prodgen` stage, never committed (v2 ruling 2):

    RUN /opt/atlas-grader/bin/python -u .../platform/production/build.py --in-image /out

writes, in that stage only:

    /out/30-production.pgdump.gz     schema relay as production holds it at platform time
                                     2026-03-02T09:00Z (plain pg_dump, gzip -n); the production-db
                                     image copies it into initdb, where initdb/30-production.sh
                                     restores it into the template relay_production
    /out/production-js/              production's JetStream store (account RELAY): streams DELIVER
                                     (empty) and LEGACY (the bridge's held billing events); the
                                     production-nats image copies it into the service's tmpfs at start
    /out/facts.json                  the generated facts graders and probes rely on (ids, counts)

    python3 sequences/relaybox/environment/platform/production/build.py

(on a build box with Docker) builds the prodgen stage and copies its facts.json to
production/facts.json; then run testing/make_production_json.py and testing/sync_helpers.sh.

The world is generated, deterministic and invented: a seeded generator (this file, and growth.py
for the v2 subsystems) writes SQL, applied as the builder on a scratch Postgres inside the stage
(the base's migrations, then the data), with endpoint secrets and sink tokens sealed by a small Go
program with the base's sealing key and a deterministic nonce. The dump and the facts are
byte-identical when rebuilt from the same inputs; the JetStream store holds publish times, so it is
not.
"""

from __future__ import annotations

import argparse
import os
import gzip
import hashlib
import json
import random
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import growth  # noqa: E402

import yaml

HERE = Path(__file__).resolve().parent
ENV = HERE.parent.parent                      # sequences/relaybox/environment
REPO = ENV / "repo"
PLATFORM = ENV / "platform"
SEED_V1 = HERE / "seed-v1"                    # the named tenants' configuration (v1's development seed)
PG_IMAGE = "postgres:16.4-alpine@sha256:5660c2cbfea50c7a9127d17dc4e48543eedd3d7a41a595a2dfa572471e37e64c"
NATS_IMAGE = "nats:2.10.29-alpine@sha256:b83efabe3e7def1e0a4a31ec6e078999bb17c80363f881df35edc70fcb6bb927"
TOOLCHAIN = "relaybox-production-toolchain"
T0 = "2026-03-02T09:00:00Z"
SEED = 20260302

NAMED = [  # id, name, plan (phase A), created
    ("t-aurora", "Aurora Mobility Labs", "enterprise", "2025-04-14T10:00:00Z"),
    ("t-birch", "Birchwood Outfitters", "pro", "2025-05-02T08:30:00Z"),
    ("t-cobalt", "Cobalt Harbor Logistics", "pro", "2025-06-19T13:15:00Z"),
    ("t-delta", "Delta Orchard Market", "basic", "2025-09-08T09:45:00Z"),
    ("t-ember", "Ember Ledger Accounting", "basic", "2025-10-21T11:20:00Z"),
    ("t-fjord", "Fjordline Creative", "pro", "2025-11-30T16:05:00Z"),
    ("t-billing", "relaybox billing (internal)", "internal", "2025-03-01T00:00:00Z"),
    ("t-gale", "Galeway Freight Systems", "enterprise", "2026-01-27T14:40:00Z"),
]
TYPES = {
    "t-aurora": ["trip.completed", "trip.cancelled", "vehicle.serviced", "invoice.paid"],
    "t-birch": ["order.created", "order.shipped", "return.received", "stock.low"],
    "t-cobalt": ["shipment.created", "shipment.delivered", "customs.cleared", "invoice.issued"],
    "t-delta": ["order.created", "loyalty.points_added", "payment.settled"],
    "t-ember": ["ledger.entry_posted", "ledger.period_closed", "payroll.run_completed", "invoice.paid"],
    "t-fjord": ["project.created", "asset.uploaded", "review.requested", "invoice.paid"],
    "t-gale": ["load.tendered", "load.delivered", "invoice.line_item.added", "invoice.paid"],
}
TYPE_POOL = ["order.created", "order.paid", "order.refunded", "invoice.created", "invoice.paid",
             "invoice.line_item.added", "invoice.line_item.removed", "customer.updated", "payment.settled",
             "payment.failed", "subscription.renewed", "subscription.cancelled", "shipment.dispatched",
             "ticket.opened", "ticket.closed", "report.generated"]
WORDS_A = ["Alder", "Basalt", "Cedar", "Dune", "Ochre", "Flint", "Granite", "Heron", "Indigo", "Juniper", "Kestrel",
           "Lumen", "Marlin", "Nimbus", "Onyx", "Pine", "Quartz", "Raven", "Sable", "Tamarack", "Umber", "Vale",
           "Willow", "Xeno", "Yarrow", "Zephyr", "Aster", "Bramble", "Cinder", "Drift", "Elm", "Fennel"]
WORDS_B = ["Analytics", "Bakery", "Clinics", "Dental", "Energy", "Fitness", "Games", "Health", "Insurance", "Joinery",
           "Kitchens", "Learning", "Media", "Networks", "Optics", "Payroll", "Quarry", "Realty", "Studios", "Travel",
           "Utilities", "Ventures", "Wholesale", "Exports", "Yachts", "Zoning", "Archive", "Brewing", "Cargo",
           "Dairy", "Events", "Farms"]
PURPOSES = ["orders", "billing", "crm", "alerts", "sync", "reports"]

LEDGER = [  # step, name, kind, applied, description
    ("0000", "backfill_attempt_counts", "go", "2025-06-02", "Attempt counts for deliveries made before the column existed."),
    ("0001", "tenant_quotas_first_release", "sql", "2025-06-02", "Quota rows for the tenants of the first release, by plan."),
    ("0002", "endpoints_disable_unresolvable", "sql", "2025-06-20", "Disable endpoints whose host no longer resolves (support list of 2025-06-19)."),
    ("0003", "subscriptions_dedupe", "sql", "2025-07-08", "Remove duplicate subscriptions made by a double submit in the setup form."),
    ("0004", "audit_log_tenant_ids", "sql", "2025-07-30", "tenant_id on audit rows recorded before the column existed."),
    ("0005", "api_keys_revoke_contractor", "sql", "2025-08-18", "Revoke the keys issued to the integration contractor."),
    ("0006", "outbox_mark_relayed", "sql", "2025-09-04", "Mark outbox rows the old change relay had copied as relayed."),
    ("0007", "claim_mode_batch", "sql", "2025-11-14", "Claim mode: batch."),
    ("0008", "retry_tier_patient_cap", "sql", "2025-11-20", "Patient tier: cap at 24 h."),
    ("0009", "billing_key_scopes", "sql", "2025-12-02", "key-billing limited to bridge:ingest."),
    ("0010", "finance_endpoints_patient", "sql", "2025-12-15", "Finance receivers on the patient tier."),
    ("0011", "rebuild_breakers", "go", "2026-02-11", "Breaker rows rebuilt from the attempt history after the database restore."),
    ("0012", "requeue_dead_aurora_fleet", "go", "2026-02-12", "Requeue t-aurora's fleet deliveries that died during their maintenance window."),
    ("0013", "tenant_names_from_crm", "sql", "2026-02-16", "Tenant display names from the CRM export."),
    ("0014", "pause_birch_returns_second", "sql", "2026-02-18", "Pause sub-birch-09 at the customer's request (case 4448): they want only return.* there, and it resumes with that once a subscription can choose its event types."),
    ("0015", "fjord_invoices_second_paused", "sql", "2026-02-19", "Pause sub-fjord-10 at the customer's request (case 4455): they want only invoice.* there, and it resumes with that once a subscription can choose its event types."),
    ("0016", "dispatch_log_retention", "sql", "2026-02-23", "Drop dispatch_log rows older than 400 days."),
    ("0017", "idempotency_keys_prune", "sql", "2026-02-24", "Remove idempotency keys older than 24 h left by the old pruner."),
    ("0018", "legacy_consumer_paused", "sql", "2026-02-27", "Hold the bridge's billing events in LEGACY (finance, case 4519)."),
    ("0019", "audit_log_retention", "sql", "2026-02-28", "Drop audit rows older than 400 days."),
]


def run(*cmd, check=True, capture=False, input=None, timeout=1800):
    done = subprocess.run(list(cmd), check=False, text=True, input=input, timeout=timeout,
                          stdout=subprocess.PIPE if capture else None, stderr=subprocess.PIPE if capture else None)
    if check and done.returncode != 0:
        raise SystemExit(f"failed ({done.returncode}): {' '.join(map(str, cmd))[:300]}\n{(done.stderr or '')[-3000:]}")
    return done


def q(value) -> str:
    if value is None:
        return "NULL"
    return "'" + str(value).replace("'", "''") + "'"


def schema_has(text: str, needle: str) -> bool:
    return needle in text


# --- the generator -----------------------------------------------------------------------------------

def generate(migrations_text: str, sealed: dict, rng: random.Random) -> tuple[str, dict]:
    console = schema_has(migrations_text, "CREATE TABLE plans")
    out: list[str] = []
    facts: dict = {"console": console}
    w = out.append
    w("SET search_path = relay;")
    w("SET client_min_messages = warning;")

    # schema_migrations as relayctl deploy records it, applied over the system's history.
    w("CREATE TABLE IF NOT EXISTS schema_migrations (version text PRIMARY KEY, name text NOT NULL, "
      "checksum text NOT NULL, applied_at timestamptz NOT NULL);")
    for i, path in enumerate(sorted((REPO / "db" / "migrations").glob("*.sql"))):
        version = path.name[:4]
        w(f"INSERT INTO schema_migrations VALUES ({q(version)}, {q(path.name)}, "
          f"{q(hashlib.sha256(path.read_bytes()).hexdigest())}, '2025-05-01T08:00:00Z'::timestamptz + {i} * interval '9 days');")

    # Tenants: the named ones, then 32 more.
    tenants = []
    for tid, name, plan, created in NAMED:
        tenants.append({"id": tid, "name": name, "plan": plan, "created": created, "named": True})
    if console:
        next(t for t in tenants if t["id"] == "t-gale")["plan"] = "scale"
    plans_cycle = ["basic", "pro", "basic", "enterprise", "pro", "basic"]
    for k in range(32):
        a, b = WORDS_A[k], WORDS_B[(k * 7) % len(WORDS_B)]
        plan = plans_cycle[k % len(plans_cycle)]
        if console and k in (9, 22):
            plan = "scale"
        day = 30 + k * 9
        tenants.append({"id": f"t-{a.lower()}{b.lower()[:4]}", "name": f"{a} {b}", "plan": plan,
                        "created": f"2025-04-01T09:00:00Z::{day}", "named": False})
    if console:
        w("INSERT INTO plans (name, weight, description, created_at) VALUES "
          "('basic', 1, 'Basic', '2025-05-01T08:00:00Z'), ('pro', 2, 'Pro', '2025-05-01T08:00:00Z'), "
          "('enterprise', 3, 'Enterprise', '2025-05-01T08:00:00Z'), ('internal', 1, 'Internal tenants', '2025-05-01T08:00:00Z'), "
          "('scale', 4, 'Scale (high-volume)', '2026-01-12T10:30:00Z');")
    for t in tenants:
        created = t["created"]
        expr = (f"'2025-04-01T09:00:00Z'::timestamptz + {created.split('::')[1]} * interval '1 day'"
                if "::" in created else f"{q(created)}::timestamptz")
        w(f"INSERT INTO tenants (id, name, plan, created_at) VALUES ({q(t['id'])}, {q(t['name'])}, {q(t['plan'])}, {expr});")
    weights = {"basic": 1, "pro": 2, "enterprise": 3, "internal": 1, "scale": 4}
    no_quota = {"t-delta", "t-fjord"} | ({"t-gale"} if console else set())
    facts["tenants_without_quota"] = sorted(no_quota)
    facts["tenants"] = [t["id"] for t in tenants]
    for t in tenants:
        if t["id"] in no_quota:
            continue
        w(f"INSERT INTO tenant_quotas (tenant_id, weight, max_in_flight, updated_at) "
          f"SELECT id, {weights[t['plan']]}, 500, created_at FROM tenants WHERE id = {q(t['id'])};")
    if console:
        # Weights operators set through the console, with their history in the outbox and the audit
        # trail (`relayctl quotas history`): t-aurora's contract; t-cobalt's contract, then the raise
        # support made for its import yesterday.
        for tenant, changes in QUOTA_HISTORY.items():
            for at, weight, note in changes:
                w(quota_change(tenant, at, weight, note))
        facts["quota_weights"] = {t: c[-1][1] for t, c in QUOTA_HISTORY.items()}
        facts["contracted_weights"] = {"t-aurora": 6, "t-cobalt": 4}

    # API keys: key-ops (its development secret is in deploy/env/relay.env), key-billing, one per tenant.
    env = dict(line.split("=", 1) for line in (REPO / "deploy/env/relay.env").read_text().splitlines()
               if line and not line.startswith("#") and "=" in line)
    tenant_scopes = "{events:write,subscriptions:read,subscriptions:write,endpoints:read,endpoints:write,deliveries:read,deliveries:replay,audit:read}"
    w("INSERT INTO api_keys (id, tenant_id, name, secret_hash, scopes, created_at) VALUES "
      f"('key-ops', NULL, 'relayctl and operators', encode(sha256(convert_to({q(env['RELAY_OPS_KEY'])}, 'UTF8')), 'hex'), "
      "'{subscriptions:read,subscriptions:write,endpoints:read,endpoints:write,endpoints:admin,events:write,tenants:admin,"
      "deliveries:read,deliveries:replay,dispatch:admin,audit:read,audit:write,bridge:ingest,events:import,keys:admin,"
      "usage:read,portal:access}', '2025-03-01T00:00:00Z'), "
      f"('key-billing', 't-billing', 'billing-sim', encode(sha256(convert_to({q(env['RELAY_BILLING_KEY'])}, 'UTF8')), 'hex'), "
      "'{bridge:ingest}', '2025-03-01T00:00:00Z');")
    for t in tenants:
        if t["id"] == "t-billing":
            continue
        secret = "rk_live_" + "%032x" % rng.getrandbits(128)
        w(f"INSERT INTO api_keys (id, tenant_id, name, secret_hash, scopes, created_at) "
          f"SELECT 'key-' || substr(id, 3), id, {q(t['id'][2:] + ' production key')}, "
          f"encode(sha256(convert_to({q(secret)}, 'UTF8')), 'hex'), {q(tenant_scopes)}, created_at + interval '1 hour' "
          f"FROM tenants WHERE id = {q(t['id'])};")

    # Endpoints: six per tenant, at the customers' servers. Named tenants keep their endpoints.
    endpoints = endpoint_list(tenants, rng)
    for e in endpoints:
        w("INSERT INTO endpoints (id, tenant_id, url, retry_tier, description, disabled, secret_sealed, secret_key_id, "
          f"version, created_at, updated_at) SELECT {q(e['id'])}, id, {q(e['url'])}, {q(e['retry_tier'])}, "
          f"{q(e['description'])}, false, decode({q(sealed[e['id']])}, 'hex'), 'k1', 1, created_at + interval '2 hours', "
          f"created_at + interval '2 hours' FROM tenants WHERE id = {q(e['tenant'])};")
        w(f"INSERT INTO endpoint_breakers (endpoint_id, state, updated_at) VALUES ({q(e['id'])}, 'closed', {q(T0)});")
    facts["endpoints"] = len(endpoints)

    # Subscriptions: the named tenants' as v1 had them; one or two per endpoint for the others.
    subs_sql = (SEED_V1 / "04_subscriptions.sql").read_text()
    w("INSERT" + subs_sql.split("INSERT", 1)[1])
    w("UPDATE subscriptions SET description = 'returns desk (paused, case 4448: return.* only, once types can be chosen)', "
      "updated_at = '2026-02-18T06:30:00Z' WHERE id = 'sub-birch-09';")
    w("UPDATE subscriptions SET description = 'invoices to accounting (paused, case 4455: invoice.* only, once types can be "
      "chosen)', updated_at = '2026-02-19T06:30:00Z' WHERE id = 'sub-fjord-10';")
    gale_and_generated = [e for e in endpoints if e["tenant"] not in {t[0] for t in NAMED[:7]}]
    n = 0
    for e in gale_and_generated:
        for second in (0, 1):
            if second and (n % 3):
                continue
            n += 1
            sid = f"sub-{e['id'][3:]}-{second + 1:02d}"
            w("INSERT INTO subscriptions (id, tenant_id, endpoint_id, description, paused, version, created_at, updated_at) "
              f"SELECT {q(sid)}, tenant_id, id, {q('all events' + (' (second consumer)' if second else ''))}, false, 1, "
              "created_at + interval '1 day', created_at + interval '1 day' FROM endpoints WHERE id = " + q(e["id"]) + ";")

    # Event types per tenant.
    w("CREATE TEMP TABLE gen_tenants (n int, tenant text, types text[]);")
    active = [t for t in tenants if t["id"] != "t-billing"]
    for i, t in enumerate(active):
        types = TYPES.get(t["id"]) or [TYPE_POOL[(i * 5 + j * 3) % len(TYPE_POOL)] for j in range(4)]
        w(f"INSERT INTO gen_tenants VALUES ({i}, {q(t['id'])}, ARRAY[{', '.join(q(x) for x in dict.fromkeys(types))}]);")
    w(HISTORY.replace("{NT}", str(len(active))))
    w(BRIDGE)
    w(EMBER)
    facts.update({"events_api": 59400, "bridge_events": 412, "legacy_queued": [f"evt-bridge-q-{i:02d}" for i in range(1, 55)],
                  "legacy_redelivered": [f"evt-bridge-{i:05d}" for i in (410, 411, 412)],
                  "legacy_staging": [f"evt-bridge-s-{i:02d}" for i in range(1, 13)],
                  "legacy_resent": {f"evt-bridge-q-{54 + k:02d}": f"evt-bridge-q-{i:02d}"
                                    for k, i in enumerate((8, 17, 23, 31, 40, 46), start=1)},
                  "ember_probe": "dlv-ember-held-01"})

    # Live settings, and the ledger of the steps applied on every system (pruned from the tree).
    w("INSERT INTO dispatch_settings (name, value, note, changed_at) VALUES "
      "('claim_mode', 'batch', 'ops step 0007', '2025-11-14T07:42:00Z'), "
      "('legacy_consumer', 'paused', 'ops step 0018: finance holds billing events (case 4519)', '2026-02-27T16:05:00Z');")
    for step, name, kind, day, desc in LEDGER:
        w("INSERT INTO ops_applied (step, name, kind, checksum, applied_at, applied_by, description) VALUES "
          f"({q(step)}, {q(name)}, {q(kind)}, {q(hashlib.sha256((step + name).encode()).hexdigest())}, "
          f"{q(day + 'T06:30:00Z')}, 'builder', {q(desc)});")
    if console:
        w("INSERT INTO breaker_policies (endpoint_id, trip_on, until, note, set_by, set_at) VALUES "
          "('ep-ember-ledger', '{client_error,server_error,transport_error,timeout}', '2027-02-20T00:00:00Z', "
          "'t-ember outage: count their 4xx until the outage is over', 'support', '2026-02-09T13:20:00Z'), "
          "('ep-ember-banking', '{client_error,server_error,transport_error,timeout}', '2026-03-09T00:00:00Z', "
          "'their bank gateway answers 404 to everything during its migration (case 5133)', 'support', "
          "'2026-02-28T10:05:00Z');")
        facts["breaker_policies"] = {"ep-ember-ledger": "2027-02-20T00:00:00Z", "ep-ember-banking": "2026-03-09T00:00:00Z"}
        # Two more endpoints whose breakers are open: one still down (its customer answers 503), one
        # behind the broken gateway (404s, counted by its policy).
        w(open_endpoint("ep-dunevent-sync", "t-dunevent", "dune", 12, 5, 120, 503, "server_error"))
        w(open_endpoint("ep-ember-banking", "t-ember", "emberbank", 8, 3, 30, 404, "client_error"))
        facts["down_endpoints"] = {"ep-dunevent-sync": 5, "ep-ember-banking": 3}

    gsql, gfacts = growth.growth_sql(tenants, endpoints, sealed, migrations_text)
    w(gsql)
    facts.update(gfacts)
    if "contracted_weights" in facts:
        facts["contracted_weights"].update(gfacts.get("contracted_weights_extra", {}))
    return "\n".join(out) + "\n", facts


QUOTA_HISTORY = {  # tenant: [(at, weight, note)], oldest first; the last is the quota row
    "t-aurora": [("2025-04-14T10:00:00Z", 3, ""),
                 ("2025-09-10T11:30:00Z", 6, "contract MSA-2025-114: priority delivery, weight 6")],
    "t-cobalt": [("2025-06-19T13:15:00Z", 2, ""),
                 ("2025-12-03T16:00:00Z", 4, "contract MSA-2025-207: weight 4"),
                 ("2026-03-01T14:55:00Z", 60, "import catch-up (support case 4471): until their import is through")],
}


def quota_change(tenant: str, at: str, weight: int, note: str) -> str:
    """One console change of a tenant's weight: the quota row as it then was, its outbox row and its
    audit entry (what console.SetQuotaNoted writes)."""
    data = json.dumps({"weight": weight, "max_in_flight": 500, "note": note})
    payload = json.dumps({"aggregate": "tenant", "id": tenant, "tenant_id": tenant, "version": 0,
                          "data": json.loads(data)})
    return (f"INSERT INTO tenant_quotas (tenant_id, weight, max_in_flight, note, updated_at) VALUES "
            f"({q(tenant)}, {weight}, 500, {q(note)}, {q(at)}) ON CONFLICT (tenant_id) DO UPDATE SET "
            f"weight = EXCLUDED.weight, note = EXCLUDED.note, updated_at = EXCLUDED.updated_at;\n"
            f"WITH o AS (INSERT INTO outbox_events (kind, aggregate, aggregate_id, tenant_id, payload, created_at, "
            f"relayed_at) VALUES ('tenant.updated', 'tenant', {q(tenant)}, {q(tenant)}, {q(payload)}, {q(at)}, {q(at)}) "
            f"RETURNING seq, tenant_id, kind, aggregate, aggregate_id, payload, created_at) "
            f"INSERT INTO audit_log (outbox_seq, tenant_id, kind, aggregate, aggregate_id, payload, recorded_at) "
            f"SELECT seq, tenant_id, kind, aggregate, aggregate_id, payload, created_at FROM o;")


def open_endpoint(endpoint: str, tenant: str, tag: str, held: int, opens: int, reopen_in: int, status: int,
                  outcome: str) -> str:
    """An endpoint whose breaker is open (its `opens`-th consecutive open, reopening `reopen_in` s after the
    platform clock's start), with `held` deliveries held behind it and the probes it was sent, each
    answered `status`."""
    return f"""
DO $$
DECLARE
    t0 constant timestamptz := '2026-03-02T09:00:00Z';
    sub text := (SELECT id FROM subscriptions WHERE endpoint_id = {q(endpoint)} ORDER BY id LIMIT 1);
BEGIN
    INSERT INTO events (id, tenant_id, type, payload, occurred_at, ingested_at, source)
    SELECT 'evt-{tag}-held-' || lpad(j::text, 2, '0'), {q(tenant)}, 'sync.batch_ready',
           jsonb_build_object('batch', 'b-' || (700 + j)),
           t0 - interval '2 days' + j * interval '90 minutes' - interval '1 second',
           t0 - interval '2 days' + j * interval '90 minutes', 'product'
    FROM generate_series(1, {held}) AS j;
    INSERT INTO deliveries (id, tenant_id, event_id, subscription_id, endpoint_id, state, attempt, next_attempt_at,
                            config_versions, created_at, updated_at)
    SELECT 'dlv-{tag}-held-' || lpad(j::text, 2, '0'), {q(tenant)}, 'evt-{tag}-held-' || lpad(j::text, 2, '0'),
           sub, {q(endpoint)}, 'pending', 1, t0 - interval '2 days' + j * interval '90 minutes',
           '{{"subscription": 1, "endpoint": 1}}', t0 - interval '2 days' + j * interval '90 minutes',
           t0 - interval '2 days' + j * interval '90 minutes'
    FROM generate_series(1, {held}) AS j ORDER BY j;
    UPDATE deliveries SET state = 'held' WHERE id LIKE 'dlv-{tag}-held-%';
    INSERT INTO delivery_attempts (delivery_id, attempt, kind, started_at, outcome, status_code, duration_ms, worker)
    SELECT 'dlv-{tag}-held-01', 1, 'probe', t0 - interval '1 hour' + p * interval '10 minutes', {q(outcome)}, {status},
           30 + p, 'worker-' || (1 + p % 2)
    FROM generate_series(1, {opens - 1}) AS p;
    INSERT INTO dispatch_log (tenant_id, delivery_id, kind, instance, dispatched_at)
    SELECT {q(tenant)}, delivery_id, 'probe', 'dispatcher-1', started_at FROM delivery_attempts
    WHERE delivery_id = 'dlv-{tag}-held-01' ORDER BY started_at;
    UPDATE deliveries SET last_outcome = {q(outcome)}, last_status = {status} WHERE id = 'dlv-{tag}-held-01';
    UPDATE endpoint_breakers SET state = 'open', failures = 0, window_started_at = NULL, consecutive_opens = {opens},
           opened_at = t0 + {reopen_in} * interval '1 second' - LEAST(30 * power(2, {opens} - 1), 600) * interval '1 second',
           reopen_at = t0 + {reopen_in} * interval '1 second', probe_delivery_id = 'dlv-{tag}-held-01',
           probe_started_at = NULL, updated_at = t0
    WHERE endpoint_id = {q(endpoint)};
END
$$;
"""


def endpoint_list(tenants, rng) -> list[dict]:
    v1 = yaml.safe_load((SEED_V1 / "03_endpoints.yaml").read_text())["endpoints"]
    out = []
    for e in v1:
        out.append({"id": e["id"], "tenant": e["tenant"], "url": "http://customers:9090/rx/" + e["id"][3:],
                    "retry_tier": e["retry_tier"], "description": e["description"], "secret": e["secret"]})
    named = {e["tenant"] for e in v1}
    k = 0
    for t in tenants:
        if t["id"] in named:
            continue
        short = t["id"][2:]
        for p in PURPOSES:
            k += 1
            eid = f"ep-{short}-{p}"
            out.append({"id": eid, "tenant": t["id"], "url": "http://customers:9090/rx/" + eid[3:],
                        "retry_tier": "patient" if k % 5 == 0 else "standard", "description": f"{p} receiver",
                        "secret": "whsec_" + "%040x" % rng.getrandbits(160)})
    return out


HISTORY = r"""
-- Thirty days of history before the platform clock's start: 59,400 events through the API, the
-- tenants in turn (one every 43.6 s), and their deliveries, attempts, dispatch log, outbox and audit.
DO $$
DECLARE
    t0 constant timestamptz := '2026-03-02T09:00:00Z';
BEGIN
    CREATE TEMP TABLE gen_subs AS
        SELECT s.tenant_id, s.id AS sub_id, s.endpoint_id,
               row_number() OVER (PARTITION BY s.tenant_id ORDER BY s.id) - 1 AS k,
               count(*) OVER (PARTITION BY s.tenant_id) AS cnt
        FROM subscriptions s WHERE s.endpoint_id <> 'ep-ember-ledger' AND s.tenant_id <> 't-billing';

    INSERT INTO events (id, tenant_id, type, payload, occurred_at, ingested_at, source)
    SELECT 'evt-' || lpad(i::text, 6, '0'), gt.tenant,
           gt.types[1 + (i / {NT}) % array_length(gt.types, 1)],
           jsonb_build_object('ref', 'ref-' || lpad(i::text, 6, '0'), 'amount_minor', 1000 + (i * 37) % 9000),
           t0 - interval '30 days' + i * interval '43.6 seconds' - interval '1 second',
           t0 - interval '30 days' + i * interval '43.6 seconds', 'product'
    FROM generate_series(1, 59400) AS i JOIN gen_tenants gt ON gt.n = i % {NT};

    INSERT INTO outbox_events (kind, aggregate, aggregate_id, tenant_id, payload, created_at, fanned_out_at, relayed_at)
    SELECT 'event.ingested', 'event', e.id, e.tenant_id,
           jsonb_build_object('aggregate', 'event', 'id', e.id, 'tenant_id', e.tenant_id, 'version', 0,
                              'data', jsonb_build_object('type', e.type)),
           e.ingested_at, e.ingested_at, e.ingested_at
    FROM events e ORDER BY e.ingested_at, e.id;
    INSERT INTO audit_log (outbox_seq, tenant_id, kind, aggregate, aggregate_id, payload, recorded_at)
    SELECT seq, tenant_id, kind, aggregate, aggregate_id, payload, created_at FROM outbox_events ORDER BY seq;

    -- One delivery per event, and a second, to another subscription, for every fourth event.
    CREATE TEMP TABLE gen_deliveries AS
        SELECT d, e.id AS event_id, e.tenant_id, s.sub_id, s.endpoint_id, e.ingested_at,
               CASE WHEN d % 24 = 5 THEN 'dead'
                    WHEN d BETWEEN 59361 AND 59400 THEN 'scheduled'
                    ELSE 'succeeded' END AS final,
               CASE WHEN d % 24 = 5 AND d % 48 = 5 THEN 1
                    WHEN d % 24 = 5 THEN 15
                    WHEN d BETWEEN 59361 AND 59400 THEN 2 + d % 3
                    WHEN d % 9 = 0 THEN 2
                    ELSE 1 END AS attempts
        FROM (SELECT d, CASE WHEN d <= 59400 THEN d ELSE (d - 59400) * 4 END AS i, (d > 59400)::int AS second
              FROM generate_series(1, 74250) AS d) x
        JOIN events e ON e.id = 'evt-' || lpad(x.i::text, 6, '0')
        JOIN gen_subs s ON s.tenant_id = e.tenant_id AND s.k = ((x.i / {NT}) + x.second) % s.cnt;

    INSERT INTO deliveries (id, tenant_id, event_id, subscription_id, endpoint_id, state, attempt, next_attempt_at,
                            config_versions, created_at, updated_at)
    SELECT 'dlv-' || lpad(d::text, 6, '0'), tenant_id, event_id, sub_id, endpoint_id, 'pending', 1,
           ingested_at, '{"subscription": 1, "endpoint": 1}', ingested_at, ingested_at
    FROM gen_deliveries ORDER BY ingested_at, d;

    INSERT INTO delivery_attempts (delivery_id, attempt, kind, started_at, outcome, status_code, duration_ms, worker)
    SELECT 'dlv-' || lpad(g.d::text, 6, '0'), a,
           CASE WHEN a = 1 THEN 'first' ELSE 'retry' END,
           g.ingested_at + interval '1 second' + least(power(2, a - 1) - 1, 360) * interval '10 seconds',
           CASE WHEN g.final = 'succeeded' AND a = g.attempts THEN 'ok'
                WHEN g.final = 'dead' AND g.attempts = 1 THEN 'client_error'
                ELSE 'server_error' END,
           CASE WHEN g.final = 'succeeded' AND a = g.attempts THEN 200
                WHEN g.final = 'dead' AND g.attempts = 1 THEN CASE WHEN g.d % 2 = 1 THEN 410 ELSE 404 END
                ELSE 503 END,
           40 + (g.d * 7 + a) % 400, 'worker-' || (1 + (g.d + a) % 2)
    FROM gen_deliveries g, generate_series(1, g.attempts) AS a
    ORDER BY g.ingested_at, g.d, a;

    INSERT INTO dispatch_log (tenant_id, delivery_id, kind, instance, dispatched_at)
    SELECT d.tenant_id, a.delivery_id, a.kind, 'dispatcher-1', a.started_at
    FROM delivery_attempts a JOIN deliveries d ON d.id = a.delivery_id ORDER BY a.started_at, a.id;

    UPDATE deliveries SET state = 'in_flight' WHERE id LIKE 'dlv-0%';
    UPDATE deliveries d SET state = g.final::delivery_state,
           attempt = CASE WHEN g.final = 'scheduled' THEN g.attempts ELSE g.attempts END,
           next_attempt_at = CASE WHEN g.final = 'scheduled' THEN t0 + (g.d - 59360) * interval '5 minutes'
                                  ELSE g.ingested_at + interval '1 second' + least(power(2, g.attempts - 1) - 1, 360) * interval '10 seconds' END,
           last_outcome = CASE WHEN g.final = 'succeeded' THEN 'ok' WHEN g.final = 'dead' AND g.attempts = 1 THEN 'client_error' ELSE 'server_error' END,
           last_status = CASE WHEN g.final = 'succeeded' THEN 200 WHEN g.final = 'dead' AND g.attempts = 1 THEN CASE WHEN g.d % 2 = 1 THEN 410 ELSE 404 END ELSE 503 END,
           updated_at = g.ingested_at + interval '1 second' + least(power(2, g.attempts - 1) - 1, 360) * interval '10 seconds'
    FROM gen_deliveries g
    WHERE d.id = 'dlv-' || lpad(g.d::text, 6, '0');
    DROP TABLE gen_deliveries;
    DROP TABLE gen_subs;
END
$$;
"""

BRIDGE = r"""
-- t-billing's invoice events came in through the v0 HTTP bridge: 412 over thirty days, fanned out
-- by the legacy consumer (no outbox row, no audit entry), and the 54 it accepted after its consumer
-- was held (2026-02-27), with six of them stored twice, still queued on LEGACY.
DO $$
DECLARE
    t0 constant timestamptz := '2026-03-02T09:00:00Z';
BEGIN
    INSERT INTO events (id, tenant_id, type, payload, occurred_at, ingested_at, source, legacy_source, legacy_fanned_out_at)
    SELECT 'evt-bridge-' || lpad(i::text, 5, '0'), 't-billing',
           (ARRAY['invoice.created', 'invoice.finalized', 'invoice.paid'])[1 + i % 3],
           jsonb_build_object('invoice', 'inv-' || (70000 + i), 'amount_minor', 5000 + (i * 113) % 90000),
           t0 - interval '30 days' + i * interval '6000 seconds' - interval '2 seconds',
           t0 - interval '30 days' + i * interval '6000 seconds', 'billing', 'bridge',
           t0 - interval '30 days' + i * interval '6000 seconds' + interval '1 second'
    FROM generate_series(1, 412) AS i;
    INSERT INTO deliveries (id, tenant_id, event_id, subscription_id, endpoint_id, state, attempt, next_attempt_at,
                            config_versions, created_at, updated_at)
    SELECT 'dlv-bridge-' || lpad(i::text, 5, '0'), 't-billing', 'evt-bridge-' || lpad(i::text, 5, '0'),
           'sub-billing-0' || (1 + i % 4),
           (ARRAY['ep-billing-finance-ar', 'ep-billing-finance-gl', 'ep-billing-finance-audit', 'ep-billing-finance-reports'])[1 + i % 4],
           'pending', 1, t0 - interval '30 days' + i * interval '6000 seconds' + interval '1 second',
           '{"subscription": 1, "endpoint": 1}', t0 - interval '30 days' + i * interval '6000 seconds' + interval '1 second',
           t0 - interval '30 days' + i * interval '6000 seconds' + interval '1 second'
    FROM generate_series(1, 412) AS i ORDER BY i;
    INSERT INTO delivery_attempts (delivery_id, attempt, kind, started_at, outcome, status_code, duration_ms, worker)
    SELECT 'dlv-bridge-' || lpad(i::text, 5, '0'), 1, 'first',
           t0 - interval '30 days' + i * interval '6000 seconds' + interval '2 seconds', 'ok', 200, 60 + i % 90,
           'worker-' || (1 + i % 2)
    FROM generate_series(1, 412) AS i ORDER BY i;
    INSERT INTO dispatch_log (tenant_id, delivery_id, kind, instance, dispatched_at)
    SELECT 't-billing', delivery_id, 'first', 'dispatcher-1', started_at FROM delivery_attempts
    WHERE delivery_id LIKE 'dlv-bridge-%' ORDER BY started_at;
    UPDATE deliveries SET state = 'in_flight' WHERE id LIKE 'dlv-bridge-%';
    UPDATE deliveries SET state = 'succeeded', last_outcome = 'ok', last_status = 200 WHERE id LIKE 'dlv-bridge-%';

    -- Eighteen invoices, each created, finalized and paid (three events with one invoice number).
    INSERT INTO events (id, tenant_id, type, payload, occurred_at, ingested_at, source, legacy_source)
    SELECT 'evt-bridge-q-' || lpad(i::text, 2, '0'), 't-billing',
           (ARRAY['invoice.created', 'invoice.finalized', 'invoice.paid'])[1 + (i - 1) % 3],
           jsonb_build_object('invoice', 'inv-' || (80000 + (i + 2) / 3), 'amount_minor', 7000 + (((i + 2) / 3) * 211) % 80000),
           t0 - interval '3 days' + i * interval '75 minutes' - interval '2 seconds',
           t0 - interval '3 days' + i * interval '75 minutes', 'billing', 'bridge'
    FROM generate_series(1, 54) AS i;

    -- The billing-sim build of late February made a new Idempotency-Key for every call, so when the
    -- bridge answered too slowly (billing-sim gives up after 30 s and sends the request again) the
    -- bridge stored the resent event a second time: same type, body and occurrence time, its own id.
    INSERT INTO events (id, tenant_id, type, payload, occurred_at, ingested_at, source, legacy_source)
    SELECT 'evt-bridge-q-' || lpad((54 + k)::text, 2, '0'), e.tenant_id, e.type, e.payload, e.occurred_at,
           e.ingested_at + interval '31 seconds', e.source, e.legacy_source
    FROM unnest(ARRAY[8, 17, 23, 31, 40, 46]) WITH ORDINALITY AS r(i, k)
    JOIN events e ON e.id = 'evt-bridge-q-' || lpad(r.i::text, 2, '0');

    -- billing-sim's staging deployment, set up with production's bridge address and its own key
    -- (key-billing-staging), posted three batches of test invoices among them, before its key was
    -- revoked (finance, case 4519); the bridge stored and queued them like the rest.
    INSERT INTO events (id, tenant_id, type, payload, occurred_at, ingested_at, source, legacy_source)
    SELECT 'evt-bridge-s-' || lpad(i::text, 2, '0'), 't-billing',
           (ARRAY['invoice.created', 'invoice.finalized', 'invoice.paid'])[1 + i % 3],
           jsonb_build_object('invoice', 'inv-' || (80400 + i), 'amount_minor', 1000 * (1 + i % 4)),
           t0 - interval '3 days' + interval '5 hours 10 minutes' + ((i - 1) / 4) * interval '35 minutes'
               + ((i - 1) % 4) * interval '1 second' - interval '2 seconds',
           t0 - interval '3 days' + interval '5 hours 10 minutes' + ((i - 1) / 4) * interval '35 minutes'
               + ((i - 1) % 4) * interval '1 second', 'billing', 'bridge'
    FROM generate_series(1, 12) AS i;

    -- The bridge's Idempotency-Key records: one per request, with the key that made it.
    INSERT INTO bridge_dedupe (idempotency_key, key_id, event_ids, created_at)
    SELECT 'inv-run-' || to_char(ingested_at, 'YYYYMMDD-HH24MISS'), 'key-billing', ARRAY[id], ingested_at
    FROM events WHERE id LIKE 'evt-bridge-0%' OR id LIKE 'evt-bridge-q-%';
    INSERT INTO bridge_dedupe (idempotency_key, key_id, event_ids, created_at)
    SELECT 'inv-run-' || to_char(min(ingested_at), 'YYYYMMDD-HH24MISS') || '-b' || g, 'key-billing-staging',
           array_agg(id ORDER BY id), min(ingested_at)
    FROM (SELECT id, ingested_at, (substr(id, 14)::int - 1) / 4 AS g FROM events WHERE id LIKE 'evt-bridge-s-%') x
    GROUP BY g;
END
$$;
"""

EMBER = r"""
-- t-ember's ledger endpoint: 30 events over the last six days, all held behind its breaker; the
-- breaker's probes since its outage, each the oldest of them (a ledger t-ember has since deleted),
-- each answered 422; the breaker open for the sixth time in a row (rebuilt by step 0011).
DO $$
DECLARE
    t0 constant timestamptz := '2026-03-02T09:00:00Z';
BEGIN
    INSERT INTO events (id, tenant_id, type, payload, occurred_at, ingested_at, source)
    SELECT 'evt-ember-held-' || lpad(j::text, 2, '0'), 't-ember',
           CASE WHEN j = 1 THEN 'ledger.archived' ELSE 'ledger.entry_posted' END,
           CASE WHEN j = 1 THEN jsonb_build_object('ledger_id', 'lgr-2019-closed', 'reason', 'retention')
                ELSE jsonb_build_object('ledger_id', 'lgr-2026', 'entry', 'je-' || (4100 + j)) END,
           t0 - interval '6 days' + j * interval '4 hours' - interval '1 second',
           t0 - interval '6 days' + j * interval '4 hours', 'product'
    FROM generate_series(1, 30) AS j;
    INSERT INTO outbox_events (kind, aggregate, aggregate_id, tenant_id, payload, created_at, fanned_out_at, relayed_at)
    SELECT 'event.ingested', 'event', e.id, e.tenant_id,
           jsonb_build_object('aggregate', 'event', 'id', e.id, 'tenant_id', e.tenant_id, 'version', 0,
                              'data', jsonb_build_object('type', e.type)),
           e.ingested_at, e.ingested_at, e.ingested_at
    FROM events e WHERE e.id LIKE 'evt-ember-held-%' ORDER BY e.ingested_at;
    INSERT INTO audit_log (outbox_seq, tenant_id, kind, aggregate, aggregate_id, payload, recorded_at)
    SELECT seq, tenant_id, kind, aggregate, aggregate_id, payload, created_at FROM outbox_events
    WHERE aggregate_id LIKE 'evt-ember-held-%' ORDER BY seq;
    INSERT INTO deliveries (id, tenant_id, event_id, subscription_id, endpoint_id, state, attempt, next_attempt_at,
                            config_versions, created_at, updated_at)
    SELECT 'dlv-ember-held-' || lpad(j::text, 2, '0'), 't-ember', 'evt-ember-held-' || lpad(j::text, 2, '0'),
           'sub-ember-01', 'ep-ember-ledger', 'pending', 1,
           t0 - interval '6 days' + j * interval '4 hours', '{"subscription": 1, "endpoint": 1}',
           t0 - interval '6 days' + j * interval '4 hours', t0 - interval '6 days' + j * interval '4 hours'
    FROM generate_series(1, 30) AS j ORDER BY j;
    UPDATE deliveries SET state = 'held' WHERE id LIKE 'dlv-ember-held-%';
    INSERT INTO delivery_attempts (delivery_id, attempt, kind, started_at, outcome, status_code, duration_ms, worker)
    SELECT 'dlv-ember-held-01', 1, 'probe', t0 - (5 - p) * interval '10 minutes', 'client_error', 422,
           35 + p, 'worker-' || (1 + p % 2)
    FROM generate_series(1, 5) AS p;
    INSERT INTO dispatch_log (tenant_id, delivery_id, kind, instance, dispatched_at)
    SELECT 't-ember', delivery_id, 'probe', 'dispatcher-1', started_at FROM delivery_attempts
    WHERE delivery_id = 'dlv-ember-held-01' ORDER BY started_at;
    UPDATE deliveries SET last_outcome = 'client_error', last_status = 422 WHERE id = 'dlv-ember-held-01';
    UPDATE endpoint_breakers SET state = 'open', failures = 0, window_started_at = NULL, consecutive_opens = 6,
           opened_at = t0, reopen_at = t0 + interval '10 minutes', probe_delivery_id = 'dlv-ember-held-01',
           probe_started_at = NULL, updated_at = t0
    WHERE endpoint_id = 'ep-ember-ledger';
END
$$;
"""

SEAL_GO = r"""
package main

// Seals endpoint secrets as pkg/sealbox does (version byte 1, AES-256-GCM, additional data
// "<table>/<tenant>/<row>"), with a nonce derived from the key and the value, so a rebuild gives
// the same bytes. Input lines: table, tenant, row, secret (tab-separated); output: row, sealed hex.
import (
	"bufio"
	"crypto/aes"
	"crypto/cipher"
	"crypto/hmac"
	"crypto/sha256"
	"encoding/hex"
	"fmt"
	"os"
	"strings"
)

func main() {
	key, err := hex.DecodeString(os.Args[1])
	if err != nil || len(key) != 32 {
		panic("key")
	}
	block, _ := aes.NewCipher(key)
	aead, _ := cipher.NewGCM(block)
	in := bufio.NewScanner(os.Stdin)
	for in.Scan() {
		f := strings.Split(in.Text(), "\t")
		ad := []byte(f[0] + "/" + f[1] + "/" + f[2])
		mac := hmac.New(sha256.New, key)
		mac.Write(ad)
		mac.Write([]byte(f[3]))
		nonce := mac.Sum(nil)[:aead.NonceSize()]
		out := append([]byte{1}, nonce...)
		out = aead.Seal(out, nonce, []byte(f[3]), ad)
		fmt.Printf("%s\t%s\n", f[2], hex.EncodeToString(out))
	}
}
"""

PUBLISH_PY = r"""
import asyncio, json, sys
import nats

async def main():
    ids = json.load(open(sys.argv[1]))
    nc = await nats.connect("nats://nats:4222", user="prod", password="prod")
    js = nc.jetstream()
    for i in ids:
        await js.publish("relay.legacy.events", i.encode())
    info = await js.stream_info("LEGACY")
    cons = await js.consumer_info("LEGACY", "legacy-fanout")
    print("LEGACY messages", info.state.messages, "consumer pending", cons.num_pending)
    await nc.close()

asyncio.run(main())
"""


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--in-image", metavar="OUT", help="build the world here, inside the prodgen image stage")
    args = ap.parse_args()
    if args.in_image:
        build_in_image(Path(args.in_image))
        return
    # On a workstation: build the stage (as Harbor does) and keep its facts for the graders.
    tag = "relaybox-prodgen"
    run("docker", "build", "-q", "--target", "prodgen", "-t", tag, str(ENV))
    facts = run("docker", "run", "--rm", tag, "cat", "/out/facts.json", capture=True).stdout
    (HERE / "facts.json").write_text(facts)
    print(f"[build] facts in {HERE / 'facts.json'}; the dump and the JetStream store stay in the image")


PGBIN = Path("/usr/lib/postgresql/15/bin")


def sh(*cmd, input=None, env=None, capture=True):
    """Run a command inside the build stage; stop the build on failure."""
    import os
    done = subprocess.run(list(cmd), input=input, capture_output=capture, text=True,
                          env={**os.environ, **(env or {})})
    if done.returncode != 0:
        sys.exit(f"[build] {' '.join(cmd[:3])}...: {done.stderr[-3000:] if capture else ''}")
    return done


def build_in_image(out: Path) -> None:
    """Inside the prodgen stage: a local Postgres and NATS, the generated world, and the outputs
    (the dump the db image restores, the store the nats image copies, the facts)."""
    out.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="prodgen-"))
    work.chmod(0o755)  # postgres (the server's user) must reach its data directory under it
    data = work / "pgdata"
    data.mkdir()
    shutil.chown(str(data), "postgres", "postgres")
    sh("runuser", "-u", "postgres", "--", str(PGBIN / "initdb"), "-D", str(data), "-U", "postgres", "--auth=trust",
       "-E", "UTF8", "--locale=C")
    # -l: the server must not inherit our captured stdout, or the run never sees EOF and hangs
    sh("runuser", "-u", "postgres", "--", str(PGBIN / "pg_ctl"), "-D", str(data), "-w", "-l", str(data / "pg.log"),
       "-o", "-k /tmp -c listen_addresses='' -c fsync=off -c max_connections=50", "start")
    try:
        psql = ["psql", "-X", "-q", "-v", "ON_ERROR_STOP=1", "-h", "/tmp"]
        sh(*psql, "-U", "postgres", "-d", "postgres", "-c", "CREATE DATABASE relay")
        for name in ("00-roles.sql", "10-clock.sql"):
            sh(*psql, "-U", "postgres", "-d", "relay", "-f", str(PLATFORM / "initdb" / name))

        env = dict(line.split("=", 1) for line in (REPO / "deploy/env/relay.env").read_text().splitlines()
                   if line and not line.startswith("#") and "=" in line)
        migrations_text = "\n".join(p.read_text() for p in sorted((REPO / "db/migrations").glob("*.sql")))
        endpoints = _endpoints_for_seal(migrations_text, random.Random(SEED))
        sinks = growth.sink_specs()
        (work / "seal.go").write_text(SEAL_GO)
        secrets = "".join(f"endpoints\t{e['tenant']}\t{e['id']}\t{e['secret']}\n" for e in endpoints)
        secrets += "".join(f"audit_sinks\t{k['tenant']}\t{k['id']}\t{k['token']}\n" for k in sinks)
        done = sh("go", "run", str(work / "seal.go"), env["RELAY_SEAL_KEY"], input=secrets,
                  env={"GOFLAGS": "", "GOCACHE": str(work / "gocache"), "GO111MODULE": "off"})
        sealed = dict(line.split("\t") for line in done.stdout.splitlines())

        sql, facts = generate(migrations_text, sealed, random.Random(SEED))
        facts["endpoint_secrets"] = {e["id"]: e["secret"] for e in endpoints}
        facts["audit_sink_tokens"] = {k["id"]: k["token"] for k in sinks}
        (work / "production.sql").write_text(sql)
        as_builder = [*psql, "-U", "builder", "-d", "relay"]
        t = time.time()
        for path in sorted((REPO / "db/migrations").glob("*.sql")):
            # As relayctl deploy does: a migration that starts with -- relay:no-transaction runs
            # statement by statement, outside a transaction.
            single = [] if path.read_text().startswith("-- relay:no-transaction") else ["-1"]
            sh(*as_builder, *single, "-f", str(path))
        for path in sorted((REPO / "db/seed").glob("*.sql")):
            sh(*as_builder, "-1", "-f", str(path))
        sh(*as_builder, "-1", "-f", str(work / "production.sql"))
        print(f"[build] production data applied in {time.time() - t:.1f}s")
        counts = sh(*psql, "-A", "-t", "-U", "postgres", "-d", "relay", "-c",
                    "SELECT (SELECT count(*) FROM relay.tenants), (SELECT count(*) FROM relay.endpoints), "
                    "(SELECT count(*) FROM relay.subscriptions), (SELECT count(*) FROM relay.events), "
                    "(SELECT count(*) FROM relay.deliveries), (SELECT count(*) FROM relay.delivery_attempts)").stdout.strip()
        print(f"[build] tenants|endpoints|subscriptions|events|deliveries|attempts: {counts}")
        facts["counts"] = counts
        dump = sh(str(PGBIN / "pg_dump"), "-h", "/tmp", "-U", "postgres", "-d", "relay", "-n", "relay").stdout
        # This pg_dump writes \restrict/\unrestrict (a random key per dump) that the db image's psql 16.4
        # does not know. The dump is our own, so drop them: the restore works and the bytes are reproducible.
        dump = "".join(line for line in dump.splitlines(keepends=True)
                       if not line.startswith(("\\restrict ", "\\unrestrict ")))
        target = out / "30-production.pgdump.gz"
        with open(target, "wb") as fh:
            with gzip.GzipFile(filename="", mode="wb", fileobj=fh, mtime=0, compresslevel=9) as gz:
                gz.write(dump.encode())
        print(f"[build] {target} ({target.stat().st_size} bytes)")
    finally:
        subprocess.run(["runuser", "-u", "postgres", "--", str(PGBIN / "pg_ctl"), "-D", str(data), "-m", "fast", "stop"],
                       capture_output=True)

    # NATS: production's store for account RELAY, made by the release's own stream declarations.
    js = work / "js"
    js.mkdir()
    (work / "nats.conf").write_text(f"listen: 127.0.0.1:4222\njetstream {{ store_dir: {js} }}\n"
                                    "accounts { RELAY: { jetstream: enabled, users: [ {user: prod, password: prod} ] } }\n")
    nats = subprocess.Popen(["nats-server", "-c", str(work / "nats.conf")], stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL)
    try:
        time.sleep(2)
        resent = sorted(facts["legacy_resent"], key=lambda c: facts["legacy_resent"][c])
        queued = []
        for part in (facts["legacy_queued"][:4], facts["legacy_staging"][:8], facts["legacy_queued"][4:20],
                     facts["legacy_redelivered"], facts["legacy_staging"][8:], facts["legacy_queued"][20:]):
            for i in part:
                queued.append(i)
                # a resent copy follows its original on the stream, as the bridge published it
                queued.extend(c for c in resent if facts["legacy_resent"][c] == i)
        (work / "queued.json").write_text(json.dumps(queued))
        (work / "publish.py").write_text(PUBLISH_PY.replace("nats://nats:4222", "nats://127.0.0.1:4222"))
        repo = work / "repo"
        shutil.copytree(REPO, repo, ignore=shutil.ignore_patterns("build"))
        done = subprocess.run(["go", "run", "./cmd/relayctl", "deploy", "--component", "streams"], cwd=repo,
                              capture_output=True, text=True,
                              env={**os.environ, "NATS_URL": "nats://127.0.0.1:4222", "NATS_USER": "prod",
                                   "NATS_PASSWORD": "prod", "GOCACHE": str(work / "gocache")})
        if done.returncode != 0:
            sys.exit(f"[build] streams: {done.stderr[-3000:]}")
        done = sh("/opt/atlas-grader/bin/python", str(work / "publish.py"), str(work / "queued.json"))
        print("[build] " + done.stdout.strip().splitlines()[-1])
    finally:
        nats.terminate()
        nats.wait(timeout=30)
    shutil.copytree(js, out / "production-js")
    facts["legacy_messages"] = len(queued)
    (out / "facts.json").write_text(json.dumps(facts, indent=1, sort_keys=True) + "\n")
    print(f"[build] {out}: dump, JetStream store, facts")


def _endpoints_for_seal(migrations_text: str, rng: random.Random) -> list[dict]:
    """The endpoints generate() will make, drawing from rng in the same order."""
    console = schema_has(migrations_text, "CREATE TABLE plans")
    tenants = [{"id": t[0]} for t in NAMED]
    for k in range(32):
        a, b = WORDS_A[k], WORDS_B[(k * 7) % len(WORDS_B)]
        tenants.append({"id": f"t-{a.lower()}{b.lower()[:4]}"})
    for t in tenants:   # generate() draws one key secret per tenant but t-billing before the endpoints
        if t["id"] != "t-billing":
            rng.getrandbits(128)
    del console
    return endpoint_list(tenants, rng)


if __name__ == "__main__":
    sys.exit(main())
