-- streamyard's database cluster: its roles. Postgres runs this directory at every initdb, and the
-- data directory is tmpfs, so every reset (a restart of db) starts from exactly these files.
-- Passwords are set by platform/credentials: the builder's at every reset, the verifier's only
-- while a step is graded.
ALTER ROLE postgres PASSWORD NULL;

-- The agent, and the system it runs: owner of schema sy; may create databases (sandboxes are
-- copies of the production template).
CREATE ROLE builder LOGIN CREATEDB;
ALTER ROLE builder SET search_path = sy, public;

-- The grader: reads everything, owns nothing, is not a superuser (PLATFORMS.md, "Privileges").
CREATE ROLE verifier LOGIN BYPASSRLS;
GRANT pg_read_all_data TO verifier;
GRANT pg_signal_backend TO verifier;
