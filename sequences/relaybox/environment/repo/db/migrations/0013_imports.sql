-- History backfills through Events.Import (ADR 0017). One row per import: the tenant's pacing
-- budget for it (a token bucket in real time, shared by every relay-api process through this row)
-- and what it has stored so far.
CREATE TABLE imports (
    id             text PRIMARY KEY,
    tenant_id      text NOT NULL REFERENCES tenants (id),
    tokens         double precision NOT NULL,
    refilled_at    timestamptz NOT NULL,
    events         bigint NOT NULL DEFAULT 0,
    batches        integer NOT NULL DEFAULT 0,
    first_occurred timestamptz,
    last_occurred  timestamptz,
    started_at     timestamptz NOT NULL,
    last_batch_at  timestamptz NOT NULL,
    note           text NOT NULL DEFAULT ''
);
CREATE INDEX imports_tenant ON imports (tenant_id, started_at DESC);
