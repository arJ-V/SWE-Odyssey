-- Metering (ADR 0012): what each tenant is billed for, one row per tenant and platform day, counted
-- by relay-meter from dispatch_log (what was handed to a worker) and from replay attempts (which
-- are sent outside the claim). meter_cursors is relay-meter's own bookkeeping: how far it has
-- counted each source. A closed day no longer changes; usage_exports is each closed day as
-- handed to finance.
CREATE TABLE usage_days (
    tenant_id      text NOT NULL REFERENCES tenants (id),
    day            date NOT NULL,
    first_attempts bigint NOT NULL DEFAULT 0,
    retries        bigint NOT NULL DEFAULT 0,
    replays        bigint NOT NULL DEFAULT 0,
    releases       bigint NOT NULL DEFAULT 0,
    probes         bigint NOT NULL DEFAULT 0,
    other          bigint NOT NULL DEFAULT 0,
    payload_bytes  bigint NOT NULL DEFAULT 0,
    closed_at      timestamptz,
    PRIMARY KEY (tenant_id, day)
);
CREATE INDEX usage_days_day ON usage_days (day);

CREATE TABLE meter_cursors (
    source     text PRIMARY KEY CHECK (source IN ('dispatch_log', 'replay_attempts')),
    last_seq   bigint NOT NULL,
    updated_at timestamptz NOT NULL
);

CREATE TABLE usage_exports (
    id          text PRIMARY KEY,
    day         date NOT NULL UNIQUE,
    tenants     integer NOT NULL,
    dispatches  bigint NOT NULL,
    checksum    text NOT NULL,
    document    jsonb NOT NULL,
    status      text NOT NULL CHECK (status IN ('pending', 'acknowledged')),
    attempts    integer NOT NULL DEFAULT 0,
    last_error  text NOT NULL DEFAULT '',
    created_at  timestamptz NOT NULL,
    exported_at timestamptz,
    acked_at    timestamptz
);
