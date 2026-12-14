-- Training runs, checkpoints and provenance (ADR 0006, ADR 0007).
CREATE TABLE lm.runs (
    name           text PRIMARY KEY,
    kind           text NOT NULL CHECK (kind IN ('pretrain', 'sft')),
    recipe         text NOT NULL,             -- the recipe as it was run (YAML)
    mixture        text,                      -- pretraining: the mixture it reads
    data           text,                      -- sft: the dialog set it reads
    tokenizer      text NOT NULL,
    init_from      text,                      -- checkpoint it started from
    seed           integer NOT NULL,
    steps_planned  integer NOT NULL,
    status         text NOT NULL CHECK (status IN ('running', 'paused', 'finished', 'failed', 'superseded')),
    superseded_by  text,
    started_at     timestamptz NOT NULL DEFAULT platform.now(),
    ended_at       timestamptz,
    notes          text NOT NULL DEFAULT '',
    tags           text[] NOT NULL DEFAULT '{}',
    log            text                       -- artifact: train.log
);

CREATE TABLE lm.checkpoints (
    name            text PRIMARY KEY,          -- <run>@<step>, <run>@final, or a derived name
    run             text REFERENCES lm.runs (name),
    step            integer,
    artifact        text NOT NULL REFERENCES lm.artifacts (sha256),
    schema_version  integer NOT NULL,
    tokenizer       text NOT NULL,
    parent          text REFERENCES lm.checkpoints (name),
    has_optimizer   boolean NOT NULL DEFAULT false,
    created_at      timestamptz NOT NULL DEFAULT platform.now(),
    built_by_job    integer,
    tags            text[] NOT NULL DEFAULT '{}',
    notes           text NOT NULL DEFAULT ''
);
CREATE INDEX checkpoints_run ON lm.checkpoints (run);

CREATE TABLE lm.run_steps (
    run        text NOT NULL REFERENCES lm.runs (name),
    step       integer NOT NULL,
    doc_keys   text[] NOT NULL,
    PRIMARY KEY (run, step)
);
