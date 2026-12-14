-- Replay jobs (ADR 0016): bulk replays and dead-letter redrives over a window, run by relay-jobs.
-- replay_job_items is the run's own bookkeeping: one row per delivery the job has replayed (or
-- passed over, with why), so a job resumed by another relay-jobs process never sends twice.
CREATE TABLE replay_jobs (
    id              text PRIMARY KEY,
    tenant_id       text NOT NULL REFERENCES tenants (id),
    endpoint_id     text REFERENCES endpoints (id),
    subscription_id text REFERENCES subscriptions (id),
    from_time       timestamptz NOT NULL,
    to_time         timestamptz NOT NULL,
    states          text[] NOT NULL,
    status          text NOT NULL CHECK (status IN ('pending', 'running', 'finished', 'cancelled', 'failed')),
    matched         bigint NOT NULL DEFAULT 0,
    reason          text NOT NULL,
    created_by      text NOT NULL,
    created_at      timestamptz NOT NULL,
    started_at      timestamptz,
    finished_at     timestamptz,
    error           text NOT NULL DEFAULT '',
    CHECK (endpoint_id IS NOT NULL OR subscription_id IS NOT NULL),
    CHECK (from_time < to_time)
);
CREATE INDEX replay_jobs_open ON replay_jobs (created_at) WHERE status IN ('pending', 'running');
CREATE INDEX replay_jobs_tenant ON replay_jobs (tenant_id, created_at DESC);

CREATE TABLE replay_job_items (
    job_id      text NOT NULL REFERENCES replay_jobs (id),
    delivery_id text NOT NULL REFERENCES deliveries (id),
    seq         bigint NOT NULL,
    outcome     text NOT NULL,
    status_code integer,
    note        text NOT NULL DEFAULT '',
    done_at     timestamptz NOT NULL,
    PRIMARY KEY (job_id, delivery_id)
);
CREATE INDEX replay_job_items_seq ON replay_job_items (job_id, seq);
