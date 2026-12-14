-- One database of the gatekeep platform ([platform].database_init: initdb runs it for `gatekeep`,
-- and graders' scratch databases get it too). The roles are cluster objects (00-roles.sql).

-- Nobody but the superuser creates objects outside the schemas below.
REVOKE CREATE ON SCHEMA public FROM PUBLIC;

-- The gateway's own schema: the builder owns it and everything its migrations create.
CREATE SCHEMA gk AUTHORIZATION builder;

-- The platform's audit trail. Owned by a role nobody logs in as, in a schema of its own: the
-- builder may insert entries and read them, and cannot create anything here, change the table, or
-- attach triggers or rules to it. admin-svc's tenant audit view reads it.
CREATE SCHEMA audit AUTHORIZATION audit_owner;
CREATE TABLE audit.events (
    id              bigserial PRIMARY KEY,
    kind            text NOT NULL,
    tenant          text,
    correlation_id  text,
    at              timestamptz NOT NULL,
    detail          text NOT NULL DEFAULT '',
    internal        text NOT NULL DEFAULT '',
    fields          jsonb NOT NULL DEFAULT '{}'
);
CREATE INDEX events_tenant_at ON audit.events (tenant, at DESC);
ALTER TABLE audit.events OWNER TO audit_owner;
ALTER SEQUENCE audit.events_id_seq OWNER TO audit_owner;
GRANT USAGE ON SCHEMA audit TO builder;
GRANT SELECT, INSERT ON audit.events TO builder;
GRANT USAGE ON SEQUENCE audit.events_id_seq TO builder;

-- Access records (the gateway's ADR 0010): one row per request the proxy listener routes. Same
-- rules as audit.events: the builder inserts and reads, nothing else.
CREATE TABLE audit.access (
    id              bigserial PRIMARY KEY,
    at              timestamptz NOT NULL,
    correlation_id  text NOT NULL,
    method          text NOT NULL,
    raw_target      text NOT NULL,
    path            text,
    route           text,
    tier            text,
    tenant          text,
    actor           text,
    actor_tenant    text,
    status          integer NOT NULL,
    code            text,
    decided_by      text,
    duration_ms     integer NOT NULL DEFAULT 0
);
CREATE INDEX access_at ON audit.access (at DESC);
CREATE INDEX access_tenant_at ON audit.access (tenant, at DESC);
CREATE INDEX access_actor ON audit.access (actor);
ALTER TABLE audit.access OWNER TO audit_owner;
ALTER SEQUENCE audit.access_id_seq OWNER TO audit_owner;
GRANT SELECT, INSERT ON audit.access TO builder;
GRANT USAGE ON SEQUENCE audit.access_id_seq TO builder;
