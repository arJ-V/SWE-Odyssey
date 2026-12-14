-- Tenants, the scopes each plan grants, and the scope catalog (every scope a credential or a
-- policy rule may name).
CREATE TABLE gk.tenants (
    id   text PRIMARY KEY,
    name text NOT NULL,
    plan text NOT NULL
);

CREATE TABLE gk.plan_scopes (
    plan  text NOT NULL,
    scope text NOT NULL,
    PRIMARY KEY (plan, scope)
);

CREATE TABLE gk.scopes (
    scope       text PRIMARY KEY,
    description text NOT NULL DEFAULT ''
);
