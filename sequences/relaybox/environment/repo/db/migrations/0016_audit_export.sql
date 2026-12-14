-- Audit export (ADR 0013): tenants' SIEM sinks, and relay-audit-export's own record of where each
-- sink stands and what it shipped. A sink's token is sealed (ADR 0008, additional data
-- audit_sinks/<tenant>/<sink>). audit_sink_state.acked_seq is the last audit_log seq the sink
-- acknowledged; the exporter ships after it, in seq order. The state and the batches are the
-- exporter's bookkeeping (no outbox row: an audit entry per batch would itself be exported).
CREATE TABLE audit_sinks (
    id            text PRIMARY KEY,
    tenant_id     text NOT NULL REFERENCES tenants (id),
    url           text NOT NULL,
    format        text NOT NULL CHECK (format IN ('jsonl', 'cef')),
    aggregates    text[] NOT NULL DEFAULT '{}',
    token_sealed  bytea NOT NULL,
    token_key_id  text NOT NULL,
    created_at    timestamptz NOT NULL,
    deleted_at    timestamptz
);
CREATE INDEX audit_sinks_live ON audit_sinks (tenant_id) WHERE deleted_at IS NULL;

CREATE TABLE audit_sink_state (
    sink_id     text PRIMARY KEY REFERENCES audit_sinks (id),
    acked_seq   bigint NOT NULL,
    failures    integer NOT NULL DEFAULT 0,
    last_error  text NOT NULL DEFAULT '',
    last_try_at timestamptz,
    last_ack_at timestamptz
);

CREATE TABLE audit_sink_batches (
    id          bigserial PRIMARY KEY,
    sink_id     text NOT NULL REFERENCES audit_sinks (id),
    first_seq   bigint NOT NULL,
    last_seq    bigint NOT NULL,
    entries     integer NOT NULL,
    outcome     text NOT NULL,
    status_code integer,
    instance    text NOT NULL,
    sent_at     timestamptz NOT NULL
);
CREATE INDEX audit_sink_batches_sink ON audit_sink_batches (sink_id, id);
