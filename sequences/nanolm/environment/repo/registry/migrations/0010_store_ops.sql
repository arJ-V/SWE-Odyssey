-- Objects removed from the store, and the job that removed them (docs/policies/retention.md).
CREATE TABLE lm.store_deletions (
    id      bigserial PRIMARY KEY,
    key     text NOT NULL,
    sha256  text,
    job     integer NOT NULL,
    reason  text NOT NULL,
    at      timestamptz NOT NULL DEFAULT platform.now()
);
