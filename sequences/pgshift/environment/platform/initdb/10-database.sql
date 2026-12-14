-- The crateline database (POSTGRES_DB): the app's schema belongs to the builder; the audit trail and
-- the platform team's replay functions belong to roles nobody logs in as.

ALTER SCHEMA public OWNER TO builder;
REVOKE CREATE ON SCHEMA public FROM PUBLIC;

-- The audit trail (ADR 0005 in the repository). Rows are written by the legacy audit triggers (as
-- whoever made the change) and by the app's Auditable concern; nobody may change or delete one.
CREATE SCHEMA audit AUTHORIZATION audit_owner;
CREATE TABLE audit.audit_events (
    id            bigserial PRIMARY KEY,
    subject_table text NOT NULL,
    subject_id    bigint NOT NULL,
    action        text NOT NULL CHECK (action IN ('insert', 'update', 'delete')),
    actor         text,
    changed       jsonb NOT NULL DEFAULT '{}'::jsonb,
    occurred_at   timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX audit_events_subject ON audit.audit_events (subject_table, subject_id, id);
ALTER TABLE audit.audit_events OWNER TO audit_owner;
ALTER SEQUENCE audit.audit_events_id_seq OWNER TO audit_owner;
GRANT USAGE ON SCHEMA audit TO builder;
GRANT SELECT, INSERT ON audit.audit_events TO builder;
GRANT USAGE ON SEQUENCE audit.audit_events_id_seq TO builder;

-- Replay control on the replica, for testing (runbook replica.md in the repository). Created here on
-- the primary; they act where they are called, which is the replica.
CREATE SCHEMA platform AUTHORIZATION platform_owner;
CREATE FUNCTION platform.replay_pause() RETURNS text
    LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, pg_temp
    AS $$ SELECT pg_catalog.pg_wal_replay_pause(); SELECT pg_catalog.pg_get_wal_replay_pause_state() $$;
CREATE FUNCTION platform.replay_resume() RETURNS text
    LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, pg_temp
    AS $$ SELECT pg_catalog.pg_wal_replay_resume(); SELECT pg_catalog.pg_get_wal_replay_pause_state() $$;
CREATE FUNCTION platform.replay_state() RETURNS TABLE (pause_state text, replay_lsn pg_lsn, replay_delay interval)
    LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, pg_temp
    AS $$ SELECT pg_catalog.pg_get_wal_replay_pause_state(), pg_catalog.pg_last_wal_replay_lsn(),
                 pg_catalog.now() OPERATOR(pg_catalog.-) pg_catalog.pg_last_xact_replay_timestamp() $$;
ALTER FUNCTION platform.replay_pause() OWNER TO platform_owner;
ALTER FUNCTION platform.replay_resume() OWNER TO platform_owner;
ALTER FUNCTION platform.replay_state() OWNER TO platform_owner;
REVOKE ALL ON FUNCTION platform.replay_pause(), platform.replay_resume(), platform.replay_state() FROM PUBLIC;
GRANT USAGE ON SCHEMA platform TO builder;
GRANT EXECUTE ON FUNCTION platform.replay_pause(), platform.replay_resume(), platform.replay_state() TO builder;
