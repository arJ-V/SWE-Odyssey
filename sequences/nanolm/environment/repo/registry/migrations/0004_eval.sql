-- Frozen eval sets and eval results (ADR 0004, ADR 0011).
CREATE TABLE lm.eval_sets (
    name          text PRIMARY KEY,           -- ev-<domain>@<version>
    domain        text NOT NULL,
    version       integer NOT NULL,
    source_set    text NOT NULL,
    artifact      text NOT NULL REFERENCES lm.artifacts (sha256),
    tokenizer     text NOT NULL,
    n_members     integer NOT NULL,
    frozen_at     timestamptz NOT NULL DEFAULT platform.now(),
    built_by_job  integer,
    UNIQUE (domain, version)
);

CREATE TABLE lm.eval_results (
    id            bigserial PRIMARY KEY,
    checkpoint    text NOT NULL,
    eval_set      text NOT NULL REFERENCES lm.eval_sets (name),
    domain        text NOT NULL,
    loss          double precision NOT NULL,
    n_tokens      integer NOT NULL,
    recorded_at   timestamptz NOT NULL DEFAULT platform.now(),
    recorded_by   text NOT NULL DEFAULT current_user,
    flags         text[] NOT NULL DEFAULT '{}'
);
CREATE INDEX eval_results_checkpoint ON lm.eval_results (checkpoint);
