-- Shard sets: a source's documents, prepared and tokenized (ADR 0002, ADR 0004).
-- The set's current objects are its manifest; every manifest a set has had is a revision.
CREATE TABLE lm.shard_sets (
    name          text PRIMARY KEY,           -- <source>@<version>
    source        text NOT NULL,
    version       integer NOT NULL,
    kind          text NOT NULL DEFAULT 'docs' CHECK (kind IN ('docs', 'dialogs')),
    format        integer NOT NULL,
    tokenizer     text NOT NULL REFERENCES lm.tokenizers (name),
    manifest      text NOT NULL REFERENCES lm.artifacts (sha256),
    n_docs        integer NOT NULL,
    built_by_job  integer,
    created_at    timestamptz NOT NULL DEFAULT platform.now(),
    flags         jsonb NOT NULL DEFAULT '{}',
    UNIQUE (source, version)
);

CREATE TABLE lm.shard_set_revisions (
    set_name    text NOT NULL REFERENCES lm.shard_sets (name),
    revision    integer NOT NULL,
    manifest    text NOT NULL REFERENCES lm.artifacts (sha256),
    format      integer NOT NULL,
    reason      text NOT NULL,
    job         integer,
    at          timestamptz NOT NULL DEFAULT platform.now(),
    PRIMARY KEY (set_name, revision)
);
