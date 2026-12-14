-- The toy-compose platform's database cluster: its roles. Postgres runs this at every initdb, and
-- its data directory is tmpfs, so every reset (a restart of the db service) starts from exactly
-- this and 10-database.sql.

-- The superuser has no password: it is reachable only over the local socket inside this
-- container, which the reset controller uses through `docker exec` (platform/credentials).
ALTER ROLE postgres PASSWORD NULL;

-- The two identities. Their passwords are set by platform/credentials: the builder's (the agent)
-- at every reset, the verifier's (the grader) only while a step is graded.
CREATE ROLE builder LOGIN;
CREATE ROLE verifier LOGIN SUPERUSER;

-- The warehouse system, which owns the feed; nobody logs in as it.
CREATE ROLE warehouse NOLOGIN;
