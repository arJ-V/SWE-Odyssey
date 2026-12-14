-- The v0 HTTP bridge (legacy ingest): its Idempotency-Key dedupe, and the mark its consumer puts
-- on the events it fanned out.
CREATE TABLE bridge_dedupe (
    idempotency_key text PRIMARY KEY,
    key_id          text NOT NULL,
    event_ids       text[] NOT NULL,
    created_at      timestamptz NOT NULL
);

ALTER TABLE events ADD COLUMN legacy_fanned_out_at timestamptz;
