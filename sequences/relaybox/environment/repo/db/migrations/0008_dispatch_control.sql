-- Dispatch control (Admin.PauseDispatch), the dispatcher's live settings (ADR 0002) and singleton
-- leases (ADR 0010).
CREATE TABLE dispatch_control (
    id         boolean PRIMARY KEY DEFAULT true CHECK (id),
    paused     boolean NOT NULL DEFAULT false,
    reason     text NOT NULL DEFAULT '',
    changed_at timestamptz
);

-- The dispatcher's live settings, read by every dispatcher process as it runs (ADR 0002): one row
-- per setting. A setting without a row has its default. Rows are changed by ops steps (ADR 0009).
-- Settings: claim_mode (fair | batch; default fair), legacy_consumer (running | paused; default
-- running).
CREATE TABLE dispatch_settings (
    name       text PRIMARY KEY,
    value      text NOT NULL,
    note       text NOT NULL DEFAULT '',
    changed_at timestamptz
);

-- One row per singleton loop, from db/seed/singletons.sql. lease_until is real time.
CREATE TABLE singletons (
    name        text PRIMARY KEY,
    holder      text,
    lease_until timestamptz,
    renewed_at  timestamptz
);
