-- Fourteen days of history before the platform clock's start (2026-03-02T09:00:00Z): 2,400 events,
-- 2,900 deliveries with their attempts, the dispatch log, and the outbox and audit trail of the
-- events that came in through the API. t-billing's events came in through the v0 bridge (no outbox
-- row, no audit entry). t-ember's ledger endpoint has 30 held deliveries and the probes its breaker
-- sent since its outage. Loaded once (the first seed event is the marker). Deliveries are made
-- pending and moved along the state guard's transitions.
DO $$
DECLARE
    t0 constant timestamptz := '2026-03-02T09:00:00Z';
BEGIN
    IF EXISTS (SELECT 1 FROM events WHERE id = 'evt-seed-00001') THEN
        RETURN;
    END IF;

    CREATE TEMP TABLE seed_tenants (n int, tenant text, types text[]) ON COMMIT DROP;
    INSERT INTO seed_tenants VALUES
        (0, 't-aurora',  ARRAY['trip.completed', 'trip.cancelled', 'vehicle.serviced', 'invoice.paid']),
        (1, 't-birch',   ARRAY['order.created', 'order.shipped', 'return.received', 'stock.low']),
        (2, 't-cobalt',  ARRAY['shipment.created', 'shipment.delivered', 'customs.cleared', 'invoice.issued']),
        (3, 't-delta',   ARRAY['order.created', 'loyalty.points_added', 'payment.settled']),
        (4, 't-ember',   ARRAY['ledger.entry_posted', 'ledger.period_closed', 'payroll.run_completed', 'invoice.paid']),
        (5, 't-fjord',   ARRAY['project.created', 'asset.uploaded', 'review.requested', 'invoice.paid']),
        (6, 't-billing', ARRAY['invoice.created', 'invoice.finalized', 'invoice.paid']);

    -- The subscriptions history was delivered to (not t-ember's ledger endpoint, whose deliveries
    -- are below), numbered per tenant.
    CREATE TEMP TABLE seed_subs ON COMMIT DROP AS
        SELECT s.tenant_id, s.id AS sub_id, s.endpoint_id,
               row_number() OVER (PARTITION BY s.tenant_id ORDER BY s.id) - 1 AS k,
               count(*) OVER (PARTITION BY s.tenant_id) AS cnt
        FROM subscriptions s WHERE s.endpoint_id <> 'ep-ember-ledger';

    -- 2,370 events, one every 504 s, the tenants in turn.
    INSERT INTO events (id, tenant_id, type, payload, occurred_at, ingested_at, source, legacy_source, legacy_fanned_out_at)
    SELECT 'evt-seed-' || lpad(i::text, 5, '0'), st.tenant,
           st.types[1 + (i / 7) % array_length(st.types, 1)],
           jsonb_build_object('ref', 'ref-' || lpad(i::text, 5, '0'), 'amount_minor', 1000 + (i * 37) % 9000),
           t0 - interval '14 days' + i * interval '504 seconds' - interval '1 second',
           t0 - interval '14 days' + i * interval '504 seconds',
           CASE WHEN st.tenant = 't-billing' THEN 'billing' ELSE 'product' END,
           CASE WHEN st.tenant = 't-billing' THEN 'bridge' END,
           CASE WHEN st.tenant = 't-billing' THEN t0 - interval '14 days' + i * interval '504 seconds' + interval '1 second' END
    FROM generate_series(1, 2370) AS i JOIN seed_tenants st ON st.n = i % 7;

    -- 30 events of t-ember's ledger, one every 4 h from six days ago; the first is about a ledger
    -- t-ember has since deleted.
    INSERT INTO events (id, tenant_id, type, payload, occurred_at, ingested_at, source)
    SELECT 'evt-seed-held-' || lpad(j::text, 2, '0'), 't-ember',
           CASE WHEN j = 1 THEN 'ledger.archived' ELSE 'ledger.entry_posted' END,
           CASE WHEN j = 1 THEN jsonb_build_object('ledger_id', 'lgr-2019-closed', 'reason', 'retention')
                ELSE jsonb_build_object('ledger_id', 'lgr-2026', 'entry', 'je-' || (4100 + j)) END,
           t0 - interval '6 days' + j * interval '4 hours' - interval '1 second',
           t0 - interval '6 days' + j * interval '4 hours', 'product'
    FROM generate_series(1, 30) AS j;

    -- The outbox and the audit trail of the events that came in through the API.
    INSERT INTO outbox_events (kind, aggregate, aggregate_id, tenant_id, payload, created_at, fanned_out_at, relayed_at)
    SELECT 'event.ingested', 'event', e.id, e.tenant_id,
           jsonb_build_object('aggregate', 'event', 'id', e.id, 'tenant_id', e.tenant_id, 'version', 0,
                              'data', jsonb_build_object('type', e.type)),
           e.ingested_at, e.ingested_at, e.ingested_at
    FROM events e WHERE e.legacy_source IS NULL ORDER BY e.ingested_at, e.id;
    INSERT INTO audit_log (outbox_seq, tenant_id, kind, aggregate, aggregate_id, payload, recorded_at)
    SELECT seq, tenant_id, kind, aggregate, aggregate_id, payload, created_at FROM outbox_events ORDER BY seq;

    -- 2,870 deliveries: one for each of the 2,370 events (d = event number), and a second, to
    -- another subscription, for every fourth of the first 2,000 (d = 2,371 to 2,870).
    CREATE TEMP TABLE seed_deliveries ON COMMIT DROP AS
        SELECT d, e.id AS event_id, e.tenant_id, s.sub_id, s.endpoint_id, e.ingested_at,
               CASE WHEN d % 24 = 5 THEN 'dead'
                    WHEN d BETWEEN 2329 AND 2370 THEN 'scheduled'
                    ELSE 'succeeded' END AS final,
               CASE WHEN d % 24 = 5 AND d % 48 = 5 THEN 1
                    WHEN d % 24 = 5 THEN 15
                    WHEN d BETWEEN 2329 AND 2370 THEN 2 + d % 3
                    WHEN d % 9 = 0 THEN 2
                    ELSE 1 END AS attempts
        FROM (SELECT d, CASE WHEN d <= 2370 THEN d ELSE (d - 2370) * 4 END AS i, (d > 2370)::int AS second
              FROM generate_series(1, 2870) AS d) x
        JOIN events e ON e.id = 'evt-seed-' || lpad(x.i::text, 5, '0')
        JOIN seed_subs s ON s.tenant_id = e.tenant_id AND s.k = ((x.i / 7) + x.second) % s.cnt;

    INSERT INTO deliveries (id, tenant_id, event_id, subscription_id, endpoint_id, state, attempt, next_attempt_at,
                            config_versions, created_at, updated_at)
    SELECT 'dlv-seed-' || lpad(d::text, 5, '0'), tenant_id, event_id, sub_id, endpoint_id, 'pending', 1,
           ingested_at, '{"subscription": 1, "endpoint": 1}', ingested_at, ingested_at
    FROM seed_deliveries ORDER BY d;

    -- Their attempts: retries 10 s apart, doubling; the last one answered as the final state says.
    INSERT INTO delivery_attempts (delivery_id, attempt, kind, started_at, outcome, status_code, duration_ms, worker)
    SELECT 'dlv-seed-' || lpad(sd.d::text, 5, '0'), a,
           CASE WHEN a = 1 THEN 'first' ELSE 'retry' END,
           sd.ingested_at + interval '1 second' + least(power(2, a - 1) - 1, 360) * interval '10 seconds',
           CASE WHEN sd.final = 'succeeded' AND a = sd.attempts THEN 'ok'
                WHEN sd.final = 'dead' AND sd.attempts = 1 THEN 'client_error'
                ELSE 'server_error' END,
           CASE WHEN sd.final = 'succeeded' AND a = sd.attempts THEN 200
                WHEN sd.final = 'dead' AND sd.attempts = 1 THEN CASE WHEN sd.d % 2 = 1 THEN 410 ELSE 422 END
                ELSE 503 END,
           40 + (sd.d * 7 + a) % 400, 'worker-' || (1 + (sd.d + a) % 2)
    FROM seed_deliveries sd, generate_series(1, sd.attempts) AS a
    ORDER BY sd.d, a;

    INSERT INTO dispatch_log (tenant_id, delivery_id, kind, instance, dispatched_at)
    SELECT d.tenant_id, a.delivery_id, a.kind, 'dispatcher-1', a.started_at
    FROM delivery_attempts a JOIN deliveries d ON d.id = a.delivery_id ORDER BY a.started_at, a.id;

    -- Along the guard's transitions: pending -> in_flight -> succeeded, dead or scheduled.
    UPDATE deliveries SET state = 'in_flight' WHERE id LIKE 'dlv-seed-%';
    UPDATE deliveries d SET state = sd.final::delivery_state,
           attempt = CASE WHEN sd.final = 'scheduled' THEN sd.attempts END,
           next_attempt_at = CASE WHEN sd.final = 'scheduled' THEN t0 + (sd.d - 2328) * interval '5 minutes'
                                  ELSE sd.ingested_at + interval '1 second' + least(power(2, sd.attempts - 1) - 1, 360) * interval '10 seconds' END,
           last_outcome = a.outcome, last_status = a.status_code,
           updated_at = a.started_at
    FROM seed_deliveries sd
    JOIN delivery_attempts a ON a.delivery_id = 'dlv-seed-' || lpad(sd.d::text, 5, '0') AND a.attempt = sd.attempts
    WHERE d.id = 'dlv-seed-' || lpad(sd.d::text, 5, '0');

    -- t-ember's ledger endpoint: 30 held deliveries, and the probes its breaker sent since its
    -- outage, each the oldest of them, each answered 422.
    INSERT INTO deliveries (id, tenant_id, event_id, subscription_id, endpoint_id, state, attempt, next_attempt_at,
                            config_versions, created_at, updated_at)
    SELECT 'dlv-seed-held-' || lpad(j::text, 2, '0'), 't-ember', 'evt-seed-held-' || lpad(j::text, 2, '0'),
           'sub-ember-01', 'ep-ember-ledger', 'pending', 1,
           t0 - interval '6 days' + j * interval '4 hours', '{"subscription": 1, "endpoint": 1}',
           t0 - interval '6 days' + j * interval '4 hours', t0 - interval '6 days' + j * interval '4 hours'
    FROM generate_series(1, 30) AS j ORDER BY j;
    UPDATE deliveries SET state = 'held' WHERE id LIKE 'dlv-seed-held-%';
    INSERT INTO delivery_attempts (delivery_id, attempt, kind, started_at, outcome, status_code, duration_ms, worker)
    SELECT 'dlv-seed-held-01', 1, 'probe', t0 - (5 - p) * interval '10 minutes', 'client_error', 422,
           35 + p, 'worker-' || (1 + p % 2)
    FROM generate_series(1, 5) AS p;
    INSERT INTO dispatch_log (tenant_id, delivery_id, kind, instance, dispatched_at)
    SELECT 't-ember', delivery_id, 'probe', 'dispatcher-1', started_at FROM delivery_attempts
    WHERE delivery_id = 'dlv-seed-held-01' ORDER BY started_at;
    UPDATE deliveries SET last_outcome = 'client_error', last_status = 422 WHERE id = 'dlv-seed-held-01';
END
$$;
