-- Retry tiers (ADR 0006), endpoints and subscriptions.
CREATE TABLE retry_tiers (
    name         text PRIMARY KEY,
    base_seconds bigint NOT NULL CHECK (base_seconds > 0),
    factor       bigint NOT NULL CHECK (factor >= 1),
    cap_seconds  bigint NOT NULL CHECK (cap_seconds > 0),
    max_attempts integer NOT NULL CHECK (max_attempts > 0)
);

CREATE TABLE endpoints (
    id            text PRIMARY KEY,
    tenant_id     text NOT NULL REFERENCES tenants (id),
    url           text NOT NULL,
    retry_tier    text NOT NULL REFERENCES retry_tiers (name),
    description   text NOT NULL DEFAULT '',
    disabled      boolean NOT NULL DEFAULT false,
    -- sealed with additional data endpoints/<tenant>/<id> (ADR 0008, db/sealed.yaml)
    secret_sealed bytea NOT NULL,
    secret_key_id text NOT NULL,
    version       bigint NOT NULL DEFAULT 1,
    created_at    timestamptz NOT NULL,
    updated_at    timestamptz NOT NULL
);
CREATE INDEX endpoints_tenant ON endpoints (tenant_id);

CREATE TABLE subscriptions (
    id          text PRIMARY KEY,
    tenant_id   text NOT NULL REFERENCES tenants (id),
    endpoint_id text NOT NULL REFERENCES endpoints (id),
    description text NOT NULL DEFAULT '',
    paused      boolean NOT NULL DEFAULT false,
    version     bigint NOT NULL DEFAULT 1,
    created_at  timestamptz NOT NULL,
    updated_at  timestamptz NOT NULL,
    deleted_at  timestamptz
);
CREATE INDEX subscriptions_tenant ON subscriptions (tenant_id) WHERE deleted_at IS NULL;
