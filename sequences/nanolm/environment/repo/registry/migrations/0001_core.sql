-- The registry's own bookkeeping: applied migrations, the job ledger, artifacts (ADR 0002, ADR 0009).
CREATE SCHEMA IF NOT EXISTS lm;

CREATE TABLE lm.schema_migrations (
    name        text PRIMARY KEY,
    sha256      text NOT NULL,
    applied_at  timestamptz NOT NULL DEFAULT platform.now()
);

CREATE TABLE lm.jobs_applied (
    number      integer PRIMARY KEY,
    name        text NOT NULL,
    kind        text NOT NULL CHECK (kind IN ('sql', 'py')),
    summary     text NOT NULL DEFAULT '',
    sha256      text NOT NULL,
    applied_at  timestamptz NOT NULL DEFAULT platform.now(),
    output      jsonb NOT NULL DEFAULT '{}'
);

CREATE TABLE lm.artifacts (
    sha256        text PRIMARY KEY,
    kind          text NOT NULL,
    size          bigint NOT NULL,
    parents       text[] NOT NULL DEFAULT '{}',
    built_by_job  integer,
    built_by_run  text,
    created_at    timestamptz NOT NULL DEFAULT platform.now(),
    meta          jsonb NOT NULL DEFAULT '{}',
    CHECK (built_by_job IS NOT NULL OR built_by_run IS NOT NULL)
);
CREATE INDEX artifacts_kind ON lm.artifacts (kind);
