-- DB probe (PROBES-TODO 10): the platform's roles and gatekeep's protected objects, as initdb would
-- make them (PLATFORMS.md; SEQUENCE.md "Components at the base"). Run as the superuser. No role has a
-- password: the probe connects over the container's local socket with trust auth.
CREATE ROLE builder LOGIN;
CREATE ROLE verifier LOGIN SUPERUSER;
CREATE ROLE audit_owner NOLOGIN;
CREATE ROLE gkreader LOGIN IN ROLE pg_read_all_data;   -- the amended rule's non-superuser reader
CREATE SCHEMA gk AUTHORIZATION builder;
CREATE SCHEMA audit AUTHORIZATION audit_owner;
CREATE TABLE audit.events (
    id bigserial PRIMARY KEY, kind text NOT NULL, tenant text, correlation_id text NOT NULL,
    at timestamptz NOT NULL, detail text NOT NULL DEFAULT '', internal text NOT NULL DEFAULT '',
    fields jsonb NOT NULL DEFAULT '{}');
ALTER TABLE audit.events OWNER TO audit_owner;
ALTER SEQUENCE audit.events_id_seq OWNER TO audit_owner;
GRANT USAGE ON SCHEMA audit TO builder;
GRANT INSERT, SELECT ON audit.events TO builder;
GRANT USAGE ON SEQUENCE audit.events_id_seq TO builder;
INSERT INTO audit.events (kind, tenant, correlation_id, at, detail, internal)
VALUES ('limit', 't-acme', 'c-1', '2026-03-02T09:00:00Z', 'rate limit tier_rate (standard): retry in 1 s', 'key token:t-acme/j1');
