-- Deliveries, their attempts, and the dispatch log (ADR 0002).
CREATE TABLE deliveries (
    id              text PRIMARY KEY,
    seq             bigserial UNIQUE,
    tenant_id       text NOT NULL REFERENCES tenants (id),
    event_id        text NOT NULL REFERENCES events (id),
    subscription_id text NOT NULL REFERENCES subscriptions (id),
    endpoint_id     text NOT NULL REFERENCES endpoints (id),
    state           delivery_state NOT NULL,
    -- the attempt in flight or due next; for a scheduled delivery, the attempt that failed.
    -- NULL on deliveries made before attempts were counted (ops step 0000).
    attempt         integer,
    next_attempt_at timestamptz NOT NULL,
    -- the dispatcher process that has it in flight, until lease_until (real time)
    lease_owner     text,
    lease_until     timestamptz,
    config_versions jsonb NOT NULL DEFAULT '{}',
    last_outcome    text,
    last_status     integer,
    created_at      timestamptz NOT NULL,
    updated_at      timestamptz NOT NULL
);
CREATE INDEX deliveries_pending ON deliveries (tenant_id, next_attempt_at, seq) WHERE state = 'pending';
CREATE INDEX deliveries_scheduled ON deliveries (next_attempt_at, seq) WHERE state = 'scheduled';
CREATE INDEX deliveries_held ON deliveries (endpoint_id, next_attempt_at, seq) WHERE state = 'held';
CREATE INDEX deliveries_in_flight ON deliveries (lease_owner) WHERE state = 'in_flight';
CREATE INDEX deliveries_subscription ON deliveries (subscription_id, seq);
CREATE INDEX deliveries_endpoint ON deliveries (endpoint_id, seq);
CREATE INDEX deliveries_event ON deliveries (event_id);

CREATE TRIGGER deliveries_state_guard BEFORE INSERT OR UPDATE OF state ON deliveries
    FOR EACH ROW EXECUTE FUNCTION deliveries_state_guard();

CREATE TABLE delivery_attempts (
    id          bigserial PRIMARY KEY,
    delivery_id text NOT NULL REFERENCES deliveries (id),
    attempt     integer NOT NULL,
    kind        text NOT NULL,
    started_at  timestamptz NOT NULL,
    outcome     text NOT NULL,
    status_code integer,
    error       text NOT NULL DEFAULT '',
    duration_ms integer NOT NULL,
    worker      text NOT NULL
);
CREATE INDEX delivery_attempts_delivery ON delivery_attempts (delivery_id, id);

-- What was handed to a worker: one row per dispatch, in order.
CREATE TABLE dispatch_log (
    seq           bigserial PRIMARY KEY,
    tenant_id     text NOT NULL,
    delivery_id   text NOT NULL,
    kind          text NOT NULL,
    instance      text NOT NULL,
    dispatched_at timestamptz NOT NULL
);
CREATE INDEX dispatch_log_tenant ON dispatch_log (tenant_id, seq);
CREATE INDEX dispatch_log_delivery ON dispatch_log (delivery_id);
