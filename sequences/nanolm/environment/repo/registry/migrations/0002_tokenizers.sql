-- Tokenizer versions (ADR 0003). A version is an artifact; its row never changes.
CREATE TABLE lm.tokenizers (
    name        text PRIMARY KEY,
    parent      text REFERENCES lm.tokenizers (name),
    artifact    text NOT NULL REFERENCES lm.artifacts (sha256),
    base_vocab  integer NOT NULL,
    specials    jsonb NOT NULL,
    normaliser  text NOT NULL,
    created_at  timestamptz NOT NULL DEFAULT platform.now(),
    built_by_job integer
);
