-- Events, the transactional outbox (ADR 0001) and the audit trail the change relay writes from it.
CREATE TABLE events (
    id             text PRIMARY KEY,
    tenant_id      text NOT NULL REFERENCES tenants (id),
    type           text NOT NULL,
    payload        jsonb NOT NULL,
    occurred_at    timestamptz NOT NULL,
    ingested_at    timestamptz NOT NULL,
    source         text NOT NULL DEFAULT '',
    correlation_id text NOT NULL DEFAULT '',
    legacy_source  text
);
CREATE INDEX events_tenant ON events (tenant_id, ingested_at);

CREATE TABLE outbox_events (
    seq           bigserial PRIMARY KEY,
    kind          text NOT NULL,
    aggregate     text NOT NULL,
    aggregate_id  text NOT NULL,
    tenant_id     text,
    payload       jsonb NOT NULL,
    created_at    timestamptz NOT NULL,
    -- event.ingested rows: when the fan-out made their deliveries
    fanned_out_at timestamptz,
    -- every row: when the change relay copied it into audit_log
    relayed_at    timestamptz
);
CREATE INDEX outbox_fan_out ON outbox_events (seq) WHERE kind = 'event.ingested' AND fanned_out_at IS NULL;
CREATE INDEX outbox_relay ON outbox_events (seq) WHERE relayed_at IS NULL;
CREATE INDEX outbox_aggregate ON outbox_events (aggregate, aggregate_id);

CREATE TABLE audit_log (
    seq          bigserial PRIMARY KEY,
    outbox_seq   bigint NOT NULL,
    tenant_id    text,
    kind         text NOT NULL,
    aggregate    text NOT NULL,
    aggregate_id text NOT NULL,
    payload      jsonb NOT NULL,
    recorded_at  timestamptz NOT NULL
);
CREATE INDEX audit_log_aggregate ON audit_log (aggregate, aggregate_id);
CREATE INDEX audit_log_tenant ON audit_log (tenant_id, seq);
