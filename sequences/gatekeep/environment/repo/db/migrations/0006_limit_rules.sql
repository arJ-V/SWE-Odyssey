-- Limiter instances from gateway/limits.toml; `params` belong to the limiter kind (ADR 0005).
CREATE TABLE gk.limit_rules (
    ord    integer NOT NULL,
    name   text PRIMARY KEY,
    kind   text NOT NULL,
    key    text NOT NULL,
    tiers  jsonb NOT NULL,
    params jsonb NOT NULL DEFAULT '{}'
);
