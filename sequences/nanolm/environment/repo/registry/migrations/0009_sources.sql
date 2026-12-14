-- The data catalog as deployed (data/mixture.yaml, synced by `lmctl deploy --component catalog`).
CREATE TABLE lm.sources (
    name        text PRIMARY KEY,
    decl        jsonb NOT NULL,
    updated_at  timestamptz NOT NULL DEFAULT platform.now()
);
