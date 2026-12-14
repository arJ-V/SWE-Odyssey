-- Plans, tenants, their dispatch quotas and API keys.

-- The plans tenants are on (ADR 0002: a plan's weight is its tenants' dispatch weight). Plans are
-- console data (ADR 0011): operators add them on each system with `relayctl plans create`.
CREATE TABLE plans (
    name        text PRIMARY KEY CHECK (name ~ '^[a-z][a-z0-9_]{0,31}$'),
    weight      integer NOT NULL CHECK (weight > 0),
    description text NOT NULL DEFAULT '',
    created_at  timestamptz NOT NULL
);

CREATE TABLE tenants (
    id         text PRIMARY KEY,
    name       text NOT NULL,
    plan       text NOT NULL REFERENCES plans (name),
    created_at timestamptz NOT NULL
);

-- A tenant's share of dispatching (ADR 0002): its weight (its plan's, or what an operator set, with
-- the reason in note), and how many of its deliveries may be in flight at once; and its expedite lane (ADR 0014), open while expedited_until is ahead of the
-- platform clock.
CREATE TABLE tenant_quotas (
    tenant_id       text PRIMARY KEY REFERENCES tenants (id),
    weight          integer NOT NULL CHECK (weight > 0),
    max_in_flight   integer NOT NULL CHECK (max_in_flight > 0),
    expedited_until timestamptz,
    -- why the weight is what it is, when an operator set it (console, ADR 0011)
    note            text NOT NULL DEFAULT '',
    updated_at      timestamptz NOT NULL
);

-- Callers' keys. A key with a tenant acts on that tenant's objects only; a key without one is a
-- platform key. The secret is stored as its hex sha256.
CREATE TABLE api_keys (
    id          text PRIMARY KEY,
    tenant_id   text REFERENCES tenants (id),
    name        text NOT NULL,
    secret_hash text NOT NULL UNIQUE,
    scopes      text[] NOT NULL,
    created_at  timestamptz NOT NULL,
    revoked_at  timestamptz
);
