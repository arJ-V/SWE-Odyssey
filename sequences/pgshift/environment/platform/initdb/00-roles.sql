-- The pgshift platform's database cluster: roles, the platform-owned schemas and pg_hba. Postgres
-- runs the files of this directory at every initdb, and the data directories of db and replica are
-- tmpfs, so every reset (a restart of db, replica and pgbouncer) starts from exactly these files.

-- The superuser has no password: it is reachable only over the local socket inside the db and
-- replica containers, which the reset controller uses through `docker exec` (platform/credentials).
ALTER ROLE postgres PASSWORD NULL;

-- The two identities. Their passwords are set by platform/credentials: the builder's (the agent,
-- and the app it runs) at every reset, the verifier's (the grader) only while a step is graded.
-- The builder may create databases: `shiftctl rehearse` copies production into crateline_rehearse, and
-- `shiftctl test --setup` makes crateline_test.
CREATE ROLE builder LOGIN CREATEDB;

-- The verifier is NOT a superuser (SEQUENCE.md, "Grading model"): it reads everything
-- (pg_read_all_data, without row-level security), sees every session and lock
-- (pg_read_all_stats), and may pause and resume the replica's replay. Nothing else: code the
-- builder defines (a trigger, a view body, a function) that ever ran as the verifier would gain
-- nothing. Its search path is fixed in every database; graders pin it again per session.
CREATE ROLE verifier LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION BYPASSRLS;
GRANT pg_read_all_data, pg_read_all_stats TO verifier;
GRANT EXECUTE ON FUNCTION pg_catalog.pg_wal_replay_pause() TO verifier;
GRANT EXECUTE ON FUNCTION pg_catalog.pg_wal_replay_resume() TO verifier;
ALTER ROLE verifier SET search_path = pg_catalog, pg_temp;

-- Physical replication for the replica's pg_basebackup and streaming (trusted on the internal
-- network for replication only; see 10-hba.sh).
CREATE ROLE replicator LOGIN REPLICATION;

-- Owners nobody logs in as: the audit trail and the platform team's functions.
CREATE ROLE audit_owner NOLOGIN;
CREATE ROLE platform_owner NOLOGIN;
GRANT EXECUTE ON FUNCTION pg_catalog.pg_wal_replay_pause() TO platform_owner;
GRANT EXECUTE ON FUNCTION pg_catalog.pg_wal_replay_resume() TO platform_owner;
