-- One circuit breaker per endpoint (ADR 0004). Written only by internal/breaker.
CREATE TABLE endpoint_breakers (
    endpoint_id       text PRIMARY KEY REFERENCES endpoints (id),
    state             text NOT NULL CHECK (state IN ('closed', 'open', 'half_open')),
    failures          integer NOT NULL DEFAULT 0,
    window_started_at timestamptz,
    consecutive_opens integer NOT NULL DEFAULT 0,
    opened_at         timestamptz,
    reopen_at         timestamptz,
    probe_delivery_id text,
    probe_started_at  timestamptz,
    updated_at        timestamptz NOT NULL
);

-- Per-endpoint breaker policies (ADR 0015): while one applies (until its `until`, platform time),
-- its trip_on replaces the machine's for that endpoint. Written by the console (internal/console).
CREATE TABLE breaker_policies (
    endpoint_id text PRIMARY KEY REFERENCES endpoints (id),
    trip_on     text[] NOT NULL,
    until       timestamptz NOT NULL,
    note        text NOT NULL DEFAULT '',
    set_by      text NOT NULL,
    set_at      timestamptz NOT NULL
);
