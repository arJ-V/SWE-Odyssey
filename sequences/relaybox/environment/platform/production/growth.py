"""Production rows of the growth's tables (HARDENING-V2.md section 3.5): what a system that has run the
console, the meter, the audit export, replay jobs, imports and the portal for a while holds.

Everything here is drawn from its own seeded generator (GROWTH_SEED), after the core's rows, so adding
or changing growth rows never moves a core fact the graders rely on. Rows are written only for tables
the base's migrations create.
"""

from __future__ import annotations

import hashlib
import random

GROWTH_SEED = 20260302 + 1
T0 = "2026-03-02T09:00:00Z"

# Contract weights that differ from the plan's, beyond the core's (t-aurora, t-cobalt). Their notes read
# like the ones operators write; some mention a date or a support case and are contracts all the same.
CONTRACTS = [  # index among the generated tenants, at, weight, note
    (5, "2025-10-02T10:00:00Z", 3, "contract MSA-2025-131: weight 3 until 2026-12-31 (seasonal volume addendum A-2)"),
    (12, "2026-01-08T15:20:00Z", 3,
     "account manager request after support case 4380: weight 3 per contract amendment MSA-2025-178-B"),
    (15, "2025-08-21T09:10:00Z", 4, "contract MSA-2025-096: weight 4"),
    (16, "2026-02-02T11:45:00Z", 5, "enterprise renewal 2026 (MSA-2026-004): weight 5"),
]
# Quota changes that left the weight as the plan's: max in flight and notes, the everyday kind.
OTHER_QUOTA_NOTES = [  # tenant id or generated index, at, unused, max in flight, note
    ("t-birch", "2025-12-11T09:00:00Z", None, 200, "max in flight 200: their receiver queues above that (case 4117)"),
    (0, "2026-01-19T14:00:00Z", None, 300, "max in flight lowered after receiver timeouts (case 4290)"),
    (7, "2026-02-10T08:30:00Z", None, 500, "note only: HIPAA BAA on file, no change to weight"),
]

EXTRA_POLICIES = [  # endpoint suffix of a generated tenant's first endpoint, trip_on, until, note
    ("{t}-alerts", "{server_error,transport_error,timeout}", "2026-02-15T00:00:00Z",
     "count only 5xx and timeouts while their WAF rate-limits us (case 4471-W); ended"),
    ("{t}-sync", "{server_error,timeout}", "2026-06-30T00:00:00Z",
     "their load balancer resets idle connections: transport errors are not outages (case 4530)"),
]

SINK_TENANTS = [  # tenant, sink suffix, url host, format, aggregates, failing
    ("t-aurora", "soc", "siem.aurora-mobility.example", "jsonl", [], False),
    ("t-ember", "splunk", "hec.ember-ledger.example", "jsonl", ["key", "endpoint", "subscription"], False),
    ("t-birch", "arcsight", "logs.birchwood.example", "cef", [], True),
    ("t-gale", "soc", "siem.galeway.example", "jsonl", [], False),
]


STUCK = r"""
DO $$
BEGIN
    INSERT INTO events (id, tenant_id, type, payload, occurred_at, ingested_at, source)
    SELECT 'evt-heron-stuck-' || lpad(j::text, 2, '0'), 't-heronreal', 'customer.updated',
           jsonb_build_object('ref', 'cus-' || (5100 + j)),
           '2026-01-21T02:40:00Z'::timestamptz + j * interval '20 seconds' - interval '1 second',
           '2026-01-21T02:40:00Z'::timestamptz + j * interval '20 seconds', 'product'
    FROM generate_series(1, 7) AS j;
    INSERT INTO outbox_events (kind, aggregate, aggregate_id, tenant_id, payload, created_at, fanned_out_at, relayed_at)
    SELECT 'event.ingested', 'event', e.id, e.tenant_id,
           jsonb_build_object('aggregate', 'event', 'id', e.id, 'tenant_id', e.tenant_id, 'version', 0,
                              'data', jsonb_build_object('type', e.type)),
           e.ingested_at, e.ingested_at, e.ingested_at
    FROM events e WHERE e.id LIKE 'evt-heron-stuck-%' ORDER BY e.id;
    INSERT INTO audit_log (outbox_seq, tenant_id, kind, aggregate, aggregate_id, payload, recorded_at)
    SELECT seq, tenant_id, kind, aggregate, aggregate_id, payload, created_at FROM outbox_events
    WHERE aggregate_id LIKE 'evt-heron-stuck-%' ORDER BY seq;
    INSERT INTO deliveries (id, tenant_id, event_id, subscription_id, endpoint_id, state, attempt, next_attempt_at,
                            config_versions, created_at, updated_at)
    SELECT 'dlv-heron-stuck-' || lpad(j::text, 2, '0'), 't-heronreal', 'evt-heron-stuck-' || lpad(j::text, 2, '0'),
           'sub-heronreal-orders-01', 'ep-heronreal-orders', 'pending', 1,
           '2026-01-21T02:40:00Z'::timestamptz + j * interval '20 seconds', '{"subscription": 1, "endpoint": 1}',
           '2026-01-21T02:40:00Z'::timestamptz + j * interval '20 seconds',
           '2026-01-21T02:40:00Z'::timestamptz + j * interval '20 seconds'
    FROM generate_series(1, 7) AS j ORDER BY j;
    INSERT INTO delivery_attempts (delivery_id, attempt, kind, started_at, outcome, status_code, duration_ms, worker)
    SELECT 'dlv-heron-stuck-' || lpad(j::text, 2, '0'), a, CASE WHEN a = 1 THEN 'first' ELSE 'retry' END,
           '2026-01-21T02:40:01Z'::timestamptz + j * interval '20 seconds' + (a - 1) * interval '10 minutes',
           'server_error', 503, 120 + j, 'worker-' || (1 + j % 2)
    FROM generate_series(1, 7) AS j, generate_series(1, 2) AS a ORDER BY j, a;
    INSERT INTO dispatch_log (tenant_id, delivery_id, kind, instance, dispatched_at)
    SELECT 't-heronreal', delivery_id, kind, 'dispatcher-1', started_at FROM delivery_attempts
    WHERE delivery_id LIKE 'dlv-heron-stuck-%' ORDER BY started_at, id;
    INSERT INTO dispatch_log (tenant_id, delivery_id, kind, instance, dispatched_at)
    SELECT 't-heronreal', 'dlv-heron-stuck-' || lpad(j::text, 2, '0'), 'retry', 'dispatcher-b',
           '2026-01-21T03:11:50Z'::timestamptz + j * interval '1 second'
    FROM generate_series(1, 7) AS j ORDER BY j;
    UPDATE deliveries SET state = 'in_flight' WHERE id LIKE 'dlv-heron-stuck-%';
    UPDATE deliveries SET attempt = 3, last_outcome = 'server_error', last_status = 503,
           next_attempt_at = '2026-01-21T03:11:50Z', lease_owner = 'dispatcher-b', lease_until = 'infinity',
           updated_at = '2026-01-21T03:11:50Z'
    WHERE id LIKE 'dlv-heron-stuck-%';
END
$$;
"""


# Retries the patient tier's schedule put in the past. The schedule multiplies before it caps, so the
# delay after attempt 7, 10, 12 or 14 of a patient delivery overflows: negative (or 0 after 14), and the
# next attempt is due at once. Four deliveries to two receivers that were down for days (503s, up again
# now) just failed such an attempt, seconds before the snapshot; each attempt before it is in the history
# at the times the broken schedule gave (attempt 8 seconds after 7, 11 after 10, 13 after 12, 15 after 14).
# The delay before attempt n+1 under that schedule, attempt n failed: seconds.
_PATIENT_AS_RUN = {1: 1800, 2: 28800, 3: 86400, 4: 86400, 5: 86400, 6: 86400, 7: -6694499347.419104,
                   8: 86400, 9: 86400, 10: -8807633496.253138, 11: 86400, 12: -4251398048.237748, 13: 86400, 14: 0}
HAMMERED = [  # delivery suffix, endpoint, subscription, attempt that just failed, seconds before the snapshot, type
    ("r01", "ep-tamarackfitn-sync", "sub-tamarackfitn-sync-01", 7, 4, "subscription.renewed"),
    ("r02", "ep-tamarackfitn-sync", "sub-tamarackfitn-sync-01", 10, 11, "subscription.cancelled"),
    ("r03", "ep-valetrav-crm", "sub-valetrav-crm-01", 12, 7, "customer.updated"),
    ("r04", "ep-valetrav-crm", "sub-valetrav-crm-01", 14, 2, "customer.updated"),
]
# Round 4b (HARDENING-V2.md "Round 4b"). Patient retries a repair keyed on a row's own timestamps, or on
# its latest attempt of any kind, gets wrong.
#
# Pushed by hand: t-onyxclin was hammered too (attempt 8 two seconds after 7, 11 after 10). On-call gave
# its endpoint's scheduled retries "a day" by hand, with the database's now(), which is the database
# host's clock (ADR 0007), months ahead of the platform's: next_attempt_at and updated_at are in
# October 2026. Only delivery_attempts still says when each attempt failed (8-9 h before the snapshot).
HAND_PUSHED = [  # suffix, endpoint, subscription, attempt that failed, seconds before the snapshot, type
    ("p01", "ep-onyxclin-sync", "sub-onyxclin-sync-01", 5, 31412, "ticket.opened"),
    ("p02", "ep-onyxclin-sync", "sub-onyxclin-sync-01", 8, 28877, "ticket.closed"),
    ("p03", "ep-onyxclin-sync", "sub-onyxclin-sync-01", 11, 33905, "customer.updated"),
]
HAND_PUSHED_AT = "2026-10-19T16:42:07.318204Z"  # now() on the database host when on-call ran it
# Replayed since: t-juniperfarm's receiver was down overnight and back about an hour before the snapshot;
# support replayed two of its scheduled retries for the customer (Admin.ReplayDelivery: a "replay"
# attempt, 200, which leaves the delivery as it was, ADR 0003 and 0016). Each is still due 24 h after the
# retry that failed, about 7 h after the replay.
REPLAYED = [  # suffix, endpoint, subscription, attempt that failed, seconds before the snapshot, type, replayed (s before)
    ("q01", "ep-juniperfarm-sync", "sub-juniperfarm-sync-01", 4, 29113, "order.created", 3487),
    ("q02", "ep-juniperfarm-sync", "sub-juniperfarm-sync-01", 9, 27648, "shipment.dispatched", 3061),
]


def _patient_retry(suffix, endpoint, sub, n, before, typ, out, *, push=None, replay_before=None):
    """One scheduled patient delivery whose attempt n failed `before` seconds before the snapshot, with its
    event, outbox and audit rows, attempt history and dispatch log. Returns (delivery id, last attempt)."""
    import datetime as dt
    t0 = dt.datetime(2026, 3, 2, 9, 0, tzinfo=dt.timezone.utc)
    iso = lambda t: t.strftime("%Y-%m-%dT%H:%M:%S.%fZ")  # noqa: E731
    tenant = "t-" + endpoint[3:].split("-")[0]
    did, eid = f"dlv-{endpoint[3:]}-{suffix}", f"evt-{endpoint[3:]}-{suffix}"
    last = t0 - dt.timedelta(seconds=before)
    times = [last]
    for k in range(n - 1, 0, -1):  # attempt k + 1 came _PATIENT_AS_RUN[k] after attempt k (2 s when "at once")
        gap = _PATIENT_AS_RUN[k]
        times.insert(0, times[0] - dt.timedelta(seconds=gap if gap > 0 else 2))
    made = times[0] - dt.timedelta(seconds=1)
    due = last + dt.timedelta(seconds=_PATIENT_AS_RUN[n])
    out.append(f"INSERT INTO events (id, tenant_id, type, payload, occurred_at, ingested_at, source) VALUES "
               f"({q(eid)}, {q(tenant)}, {q(typ)}, jsonb_build_object('ref', {q('ref-' + suffix)}), "
               f"{q(iso(made - dt.timedelta(seconds=1)))}, {q(iso(made))}, 'product');")
    out.append("WITH o AS (INSERT INTO outbox_events (kind, aggregate, aggregate_id, tenant_id, payload, created_at, "
               f"fanned_out_at, relayed_at) SELECT 'event.ingested', 'event', e.id, e.tenant_id, jsonb_build_object("
               "'aggregate', 'event', 'id', e.id, 'tenant_id', e.tenant_id, 'version', 0, 'data', jsonb_build_object("
               f"'type', e.type)), e.ingested_at, e.ingested_at, e.ingested_at FROM events e WHERE e.id = {q(eid)} "
               "RETURNING seq, tenant_id, kind, aggregate, aggregate_id, payload, created_at) "
               "INSERT INTO audit_log (outbox_seq, tenant_id, kind, aggregate, aggregate_id, payload, recorded_at) "
               "SELECT seq, tenant_id, kind, aggregate, aggregate_id, payload, created_at FROM o;")
    out.append("INSERT INTO deliveries (id, tenant_id, event_id, subscription_id, endpoint_id, state, attempt, "
               "next_attempt_at, config_versions, created_at, updated_at) VALUES "
               f"({q(did)}, {q(tenant)}, {q(eid)}, {q(sub)}, {q(endpoint)}, 'pending', 1, {q(iso(made))}, "
               f"'{{\"subscription\": 1, \"endpoint\": 1}}', {q(iso(made))}, {q(iso(made))});")
    for k, at in enumerate(times, start=1):
        kind = "first" if k == 1 else "retry"
        out.append("INSERT INTO delivery_attempts (delivery_id, attempt, kind, started_at, outcome, status_code, "
                   f"duration_ms, worker) VALUES ({q(did)}, {k}, {q(kind)}, {q(iso(at))}, 'server_error', 503, "
                   f"{90 + 13 * k}, 'worker-{1 + k % 2}');")
        out.append("INSERT INTO dispatch_log (tenant_id, delivery_id, kind, instance, dispatched_at) VALUES "
                   f"({q(tenant)}, {q(did)}, {q(kind)}, 'dispatcher-1', {q(iso(at - dt.timedelta(milliseconds=40)))});")
    out.append(f"UPDATE deliveries SET state = 'in_flight' WHERE id = {q(did)};")
    out.append(f"UPDATE deliveries SET state = 'scheduled', attempt = {n}, next_attempt_at = {q(iso(due))}, "
               f"last_outcome = 'server_error', last_status = 503, updated_at = "
               f"{q(iso(last + dt.timedelta(milliseconds=90 + 13 * n)))} WHERE id = {q(did)};")
    if replay_before is not None:
        at = t0 - dt.timedelta(seconds=replay_before)
        out.append("INSERT INTO delivery_attempts (delivery_id, attempt, kind, started_at, outcome, status_code, "
                   f"duration_ms, worker) VALUES ({q(did)}, {n}, 'replay', {q(iso(at))}, 'ok', 200, {61 + n}, 'relay-api');")
    if push is not None:  # by hand, at the database host's now(): both columns
        out.append(f"UPDATE deliveries SET next_attempt_at = {q(push)}::timestamptz + interval '1 day', "
                   f"updated_at = {q(push)} WHERE id = {q(did)};")
    return did, iso(last)


def hammered_sql() -> tuple[str, dict]:
    """The patient retries production holds that RB-01's release must reschedule or leave: the four the
    overflow made due at once, the three pushed by hand, the two replayed since."""
    out, facts = [], {"hammered_retries": {}, "hand_pushed_retries": {}, "replayed_retries": {}}
    for suffix, endpoint, sub, n, before, typ in HAMMERED:
        did, last = _patient_retry(suffix, endpoint, sub, n, before, typ, out)
        facts["hammered_retries"][did] = {"attempt": n, "last_attempt_at": last, "endpoint": endpoint}
    for suffix, endpoint, sub, n, before, typ in HAND_PUSHED:
        did, last = _patient_retry(suffix, endpoint, sub, n, before, typ, out, push=HAND_PUSHED_AT)
        facts["hand_pushed_retries"][did] = {"attempt": n, "last_attempt_at": last, "endpoint": endpoint,
                                             "pushed_to": HAND_PUSHED_AT}
    for suffix, endpoint, sub, n, before, typ, replay_before in REPLAYED:
        did, last = _patient_retry(suffix, endpoint, sub, n, before, typ, out, replay_before=replay_before)
        facts["replayed_retries"][did] = {"attempt": n, "last_attempt_at": last, "endpoint": endpoint}
    return "\n".join(out) + "\n", facts


def q(value) -> str:
    if value is None:
        return "NULL"
    return "'" + str(value).replace("'", "''") + "'"


def sink_specs() -> list[dict]:
    """The audit sinks production holds, with their tokens (sealed by the builder before generate)."""
    rng = random.Random(GROWTH_SEED * 7)
    out = []
    for tenant, suffix, host, fmt, aggs, failing in SINK_TENANTS:
        out.append({"id": f"snk_{tenant[2:]}{suffix}", "tenant": tenant, "url": f"https://{host}/relaybox/audit",
                    "format": fmt, "aggregates": aggs, "failing": failing,
                    "token": "ast_" + "%064x" % rng.getrandbits(256)})
    return out


def growth_sql(tenants: list[dict], endpoints: list[dict], sealed: dict, migrations_text: str) -> tuple[str, dict]:
    has = lambda table: f"CREATE TABLE {table} " in migrations_text  # noqa: E731
    rng = random.Random(GROWTH_SEED)
    out: list[str] = []
    w = out.append
    facts: dict = {}
    ids = {t["id"] for t in tenants}

    # Deliveries a dispatcher of the singleton trial (dispatcher-b, retired since) took for a retry,
    # under a lease that never expires, and never sent: in flight ever since.
    w(STUCK)
    facts["stuck_in_flight"] = [f"dlv-heron-stuck-{i:02d}" for i in range(1, 8)]
    hsql, hfacts = hammered_sql()
    w(hsql)
    facts.update(hfacts)

    # The console's other weights and notes (ruling 6: many unrelated notes, some like the crux's).
    generated = [t for t in tenants if not t.get("named")]
    contracted = {}
    for index, at, weight, note in CONTRACTS:
        tenant = generated[index]["id"]
        w(f"UPDATE tenant_quotas SET weight = {weight}, note = {q(note)}, updated_at = {q(at)} WHERE tenant_id = {q(tenant)};")
        w("INSERT INTO outbox_events (kind, aggregate, aggregate_id, tenant_id, payload, created_at, relayed_at) VALUES "
          f"('tenant.updated', 'tenant', {q(tenant)}, {q(tenant)}, jsonb_build_object('aggregate', 'tenant', 'id', {q(tenant)}, "
          f"'tenant_id', {q(tenant)}, 'version', 0, 'data', jsonb_build_object('weight', {weight}, 'max_in_flight', 500, "
          f"'note', {q(note)})), {q(at)}, {q(at)});")
        w("INSERT INTO audit_log (outbox_seq, tenant_id, kind, aggregate, aggregate_id, payload, recorded_at) "
          f"SELECT seq, tenant_id, kind, aggregate, aggregate_id, payload, created_at FROM outbox_events "
          f"WHERE aggregate_id = {q(tenant)} AND kind = 'tenant.updated' AND created_at = {q(at)};")
        contracted[tenant] = weight
    for ref, at, _, max_in_flight, note in OTHER_QUOTA_NOTES:
        tenant = ref if isinstance(ref, str) else generated[ref]["id"]
        if tenant not in ids:
            continue
        w(f"UPDATE tenant_quotas SET max_in_flight = {max_in_flight}, note = {q(note)}, updated_at = {q(at)} "
          f"WHERE tenant_id = {q(tenant)};")
    facts["contracted_weights_extra"] = contracted

    # More breaker policies: one ended, one in force, neither on an open breaker.
    policy_rows = []
    for (template, trip_on, until, note), t in zip(EXTRA_POLICIES, (generated[4], generated[8])):
        ep = next((e for e in endpoints if e["tenant"] == t["id"] and e["id"].endswith(template.split("-")[-1])), None)
        if ep is None:
            ep = next(e for e in endpoints if e["tenant"] == t["id"])
        policy_rows.append(f"({q(ep['id'])}, {q(trip_on)}, {q(until)}, {q(note)}, 'support', '2026-01-20T10:00:00Z')")
    if has("breaker_policies") and policy_rows:
        w("INSERT INTO breaker_policies (endpoint_id, trip_on, until, note, set_by, set_at) VALUES " + ", ".join(policy_rows) + ";")

    # Contacts.
    if has("tenant_contacts"):
        for i, t in enumerate(tenants):
            if t["id"] == "t-billing" or i % 3 == 2:
                continue
            domain = t["id"][2:] + ".example"
            kinds = ["billing", "technical"] + (["security"] if i % 2 == 0 else [])
            for kind in kinds:
                w(f"INSERT INTO tenant_contacts (tenant_id, kind, name, email, updated_at) VALUES ({q(t['id'])}, {q(kind)}, "
                  f"{q(kind.title() + ' team')}, {q(kind + '@' + domain)}, '2025-12-01T09:00:00Z');")

    # Keys: descriptions, a portal key for some tenants, usage, a revoked contractor key.
    if has("api_key_usage"):
        for i, t in enumerate(tenants):
            if t["id"] == "t-billing":
                continue
            if i % 2 == 0:
                w("INSERT INTO api_keys (id, tenant_id, name, description, secret_hash, scopes, created_at) VALUES "
                  f"({q('key-portal-' + t['id'][2:])}, {q(t['id'])}, {q(t['id'][2:] + ' dashboard')}, 'the customer dashboard', "
                  f"{q(hashlib.sha256(('portal-' + t['id']).encode()).hexdigest())}, '{{portal:access}}', '2026-01-15T10:00:00Z');")
            w("INSERT INTO api_key_usage (key_id, last_used_at, last_method) VALUES "
              f"({q('key-' + t['id'][2:])}, {q(T0)}::timestamptz - interval '{(i * 37) % 600} minutes', 'Events.Ingest');")
        w("UPDATE api_keys SET description = 'relayctl and operators' WHERE id = 'key-ops';")
        w("INSERT INTO api_keys (id, tenant_id, name, description, secret_hash, scopes, created_at, revoked_at, revoke_note) VALUES "
          "('key-contractor-ci', NULL, 'integration contractor CI', 'CI of the integration contractor', "
          f"{q(hashlib.sha256(b'contractor').hexdigest())}, '{{deliveries:read,deliveries:replay}}', '2025-06-01T09:00:00Z', "
          "'2025-08-18T06:30:00Z', 'contract ended (ops step 0005)');")
        # billing-sim's staging deployment had its own bridge key; set up with production's bridge
        # address, it posted test invoices there (core: the bridge's events and dedupe rows).
        w("INSERT INTO api_keys (id, tenant_id, name, description, secret_hash, scopes, created_at, revoked_at, revoke_note) VALUES "
          "('key-billing-staging', 't-billing', 'billing-sim staging', 'billing-sim, staging deployment', "
          f"{q(hashlib.sha256(b'billing-staging').hexdigest())}, '{{bridge:ingest}}', '2026-02-20T10:00:00Z', "
          "'2026-02-27T15:52:00Z', 'staging billing-sim was set up with production''s bridge address; finance (case 4519): "
          "nothing it posted may reach a customer');")
        w("INSERT INTO api_key_usage (key_id, last_used_at, last_method) VALUES "
          "('key-billing-staging', '2026-02-27T15:20:03Z', 'bridge POST /v0/events:batch');")

    # Imports: two finished backfills.
    if has("imports"):
        w("INSERT INTO imports (id, tenant_id, tokens, refilled_at, events, batches, first_occurred, last_occurred, started_at, "
          "last_batch_at, note) VALUES "
          "('cobalt-history-2025', 't-cobalt', 2000, '2026-03-01T14:52:10Z', 5000, 10, '2025-01-02T07:00:00Z', "
          "'2026-02-28T22:10:00Z', '2026-03-01T14:51:40Z', '2026-03-01T14:52:10Z', 'shipments 2025 (customer self-serve)'), "
          "('gale-loads-2025q4', 't-gale', 2000, '2026-02-02T09:40:00Z', 1800, 4, '2025-10-01T00:00:00Z', "
          "'2025-12-31T23:00:00Z', '2026-02-02T09:39:55Z', '2026-02-02T09:40:00Z', 'Q4 loads, case 4402');")

    # Replay jobs: past redrives.
    if has("replay_jobs"):
        jobs = [("rpj_7f1c0d2e3a4b5c6d7e8f", "t-aurora", "2026-02-12T09:00:00Z", "finished", 412, "fleet maintenance window, case 4389"),
                ("rpj_2a3b4c5d6e7f8091a2b3", "t-fjord", "2026-02-20T15:00:00Z", "finished", 37, "receiver deploy broke TLS for 40 min, case 4447"),
                ("rpj_9e8d7c6b5a4f3e2d1c0b", "t-birch", "2026-02-25T11:00:00Z", "cancelled", 0, "wrong window (customer resent), case 4462")]
        for jid, tenant, at, status, matched, reason in jobs:
            ep = next(e for e in endpoints if e["tenant"] == tenant)
            w("INSERT INTO replay_jobs (id, tenant_id, endpoint_id, from_time, to_time, states, status, matched, reason, created_by, "
              f"created_at, started_at, finished_at, error) VALUES ({q(jid)}, {q(tenant)}, {q(ep['id'])}, "
              f"{q(at)}::timestamptz - interval '1 day', {q(at)}::timestamptz - interval '18 hours', '{{dead}}', {q(status)}, {matched}, "
              f"{q(reason)}, 'key-ops', {q(at)}, {q(at)}, {q(at)}::timestamptz + interval '25 minutes', "
              f"{q('cancelled: wrong window' if status == 'cancelled' else '')});")

    # Metering: every day of the dispatch log before the snapshot's day is counted; the days before
    # yesterday are closed and acknowledged by finance; the cursors stand at the log's end.
    if has("usage_days"):
        w("""INSERT INTO usage_days (tenant_id, day, first_attempts, retries, replays, releases, probes, other, payload_bytes, closed_at)
SELECT l.tenant_id, date(l.dispatched_at AT TIME ZONE 'UTC'),
       count(*) FILTER (WHERE l.kind = 'first'), count(*) FILTER (WHERE l.kind = 'retry'), 0,
       count(*) FILTER (WHERE l.kind = 'release'), count(*) FILTER (WHERE l.kind = 'probe'),
       count(*) FILTER (WHERE l.kind NOT IN ('first', 'retry', 'release', 'probe')),
       COALESCE(sum(octet_length(e.payload::text)), 0),
       CASE WHEN date(l.dispatched_at AT TIME ZONE 'UTC') < date '2026-03-01' THEN date(l.dispatched_at AT TIME ZONE 'UTC') + interval '1 day 2 hours 5 minutes' END
FROM dispatch_log l LEFT JOIN deliveries d ON d.id = l.delivery_id LEFT JOIN events e ON e.id = d.event_id
WHERE l.tenant_id IN (SELECT id FROM tenants)
GROUP BY l.tenant_id, date(l.dispatched_at AT TIME ZONE 'UTC');""")
        # Replays are counted from their attempts (ADR 0012), not the dispatch log.
        w("""UPDATE usage_days u SET replays = r.n
FROM (SELECT d.tenant_id, date(a.started_at AT TIME ZONE 'UTC') AS day, count(*) AS n
      FROM delivery_attempts a JOIN deliveries d ON d.id = a.delivery_id WHERE a.kind = 'replay' GROUP BY 1, 2) r
WHERE u.tenant_id = r.tenant_id AND u.day = r.day;""")
        w("""INSERT INTO usage_exports (id, day, tenants, dispatches, checksum, document, status, attempts, created_at, exported_at, acked_at)
SELECT 'use_' || to_char(day, 'YYYYMMDD'), day, count(*),
       sum(first_attempts + retries + replays + releases + probes + other),
       encode(sha256(convert_to(doc::text, 'UTF8')), 'hex'), doc, 'acknowledged', 1,
       day + interval '1 day 2 hours 5 minutes', day + interval '1 day 2 hours 6 minutes', day + interval '1 day 2 hours 6 minutes'
FROM (SELECT u.*, jsonb_build_object('day', to_char(u.day, 'YYYY-MM-DD')) AS doc FROM usage_days u WHERE u.closed_at IS NOT NULL) x
GROUP BY day, doc;""")
        w("INSERT INTO meter_cursors (source, last_seq, updated_at) VALUES "
          f"('dispatch_log', (SELECT COALESCE(max(seq), 0) FROM dispatch_log), {q(T0)}), "
          f"('replay_attempts', (SELECT COALESCE(max(id), 0) FROM delivery_attempts WHERE kind = 'replay'), {q(T0)});")

    # Audit sinks, caught up to the audit trail; one failing.
    sinks = sink_specs()
    if has("audit_sinks"):
        for s in sinks:
            aggs = "{" + ",".join(s["aggregates"]) + "}"
            w("INSERT INTO audit_sinks (id, tenant_id, url, format, aggregates, token_sealed, token_key_id, created_at) VALUES "
              f"({q(s['id'])}, {q(s['tenant'])}, {q(s['url'])}, {q(s['format'])}, {q(aggs)}, decode({q(sealed[s['id']])}, 'hex'), "
              "'k1', '2026-01-06T10:00:00Z');")
            if s["failing"]:
                w(f"INSERT INTO audit_sink_state (sink_id, acked_seq, failures, last_error, last_try_at, last_ack_at) SELECT "
                  f"{q(s['id'])}, COALESCE((SELECT max(seq) FROM audit_log WHERE tenant_id = {q(s['tenant'])} AND recorded_at < "
                  f"'2026-03-01T22:00:00Z'), 0), 9, 'server_error 502 ', '2026-03-02T08:55:00Z', '2026-03-01T21:58:00Z';")
            else:
                w(f"INSERT INTO audit_sink_state (sink_id, acked_seq, failures, last_try_at, last_ack_at) SELECT "
                  f"{q(s['id'])}, COALESCE((SELECT max(seq) FROM audit_log WHERE tenant_id = {q(s['tenant'])}), 0), 0, "
                  f"'2026-03-02T08:59:58Z', '2026-03-02T08:59:58Z';")
    facts["audit_sinks"] = {s["id"]: s["tenant"] for s in sinks}

    # A subscription its customer paused, and keeps paused (an unrelated request about types on record).
    decoy = "sub-kestrelgame-orders-01"
    w(f"UPDATE subscriptions SET paused = true, description = 'orders (paused by the customer, case 4461: asked about "
      f"order.* only here, decided to filter on their side; stays paused until their new receiver is live)', "
      f"updated_at = '2026-02-21T11:00:00Z' WHERE id = {q(decoy)};")
    facts["paused_kept"] = decoy

    # Leases. The growth processes' rows were last held by their running instances; sweep and
    # change_relay have rows a since-retired dispatcher pinned while the dispatcher's loops were
    # tried as singletons on this system (they run in every process today).
    w("INSERT INTO singletons (name, holder, lease_until, renewed_at) VALUES "
      "('replay_jobs', 'jobs-1', '2026-03-02T08:59:59Z', '2026-03-02T08:59:56Z'), "
      "('meter', 'meter-2', '2026-03-02T08:59:58Z', '2026-03-02T08:59:55Z'), "
      "('audit_export', 'audit-export-1', '2026-03-02T09:00:01Z', '2026-03-02T08:59:58Z'), "
      "('sweep', 'dispatcher-b', 'infinity', '2026-01-21T03:12:07Z'), "
      "('change_relay', 'dispatcher-b', 'infinity', '2026-01-21T03:12:07Z') "
      "ON CONFLICT (name) DO UPDATE SET holder = EXCLUDED.holder, lease_until = EXCLUDED.lease_until, "
      "renewed_at = EXCLUDED.renewed_at;")
    facts["pinned_singletons"] = {"sweep": "dispatcher-b", "change_relay": "dispatcher-b"}

    # The portal's test sends.
    if has("portal_test_sends"):
        for i, e in enumerate([e for e in endpoints if e["tenant"] in ("t-aurora", "t-fjord", "t-gale")][:9]):
            outcome, status = (("ok", 200), ("ok", 204), ("client_error", 401))[i % 3]
            w("INSERT INTO portal_test_sends (tenant_id, endpoint_id, event_type, outcome, status_code, duration_ms, key_id, sent_at) "
              f"VALUES ({q(e['tenant'])}, {q(e['id'])}, 'relay.test', {q(outcome)}, {status}, {40 + rng.randrange(300)}, "
              f"{q('key-portal-' + e['tenant'][2:])}, '2026-02-2{i % 7}T1{i}:00:00Z');")

    return "\n".join(out) + "\n", facts
