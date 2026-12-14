-- The relaybox platform's database cluster: its roles. Postgres runs the files of this directory
-- at every initdb, and its data directory is tmpfs, so every reset (a restart of the db service)
-- starts from exactly these files.

-- The superuser has no password: it is reachable only over the local socket inside this
-- container, which the reset controller uses through `docker exec` (platform/credentials).
ALTER ROLE postgres PASSWORD NULL;

-- The two identities. Their passwords are set by platform/credentials: the builder's (the agent,
-- and the system it runs) at every reset, the verifier's (the grader) only while a step is graded.
-- It may create databases: `relayctl deploy --rehearse` makes its scratch database again from the
-- production template (30-production.sh).
CREATE ROLE builder LOGIN CREATEDB;
-- The verifier reads everything and writes nothing the builder owns (10-clock.sql), and it is not
-- a superuser: the platform clock's table is writable by no login role at all. Row-level security
-- does not apply to it, so a policy the builder adds never runs in a grader's session.
CREATE ROLE verifier LOGIN CREATEDB BYPASSRLS;
GRANT pg_read_all_data TO verifier;

-- The owner of the platform clock (schema platform); nobody logs in as it.
CREATE ROLE platform NOLOGIN;
