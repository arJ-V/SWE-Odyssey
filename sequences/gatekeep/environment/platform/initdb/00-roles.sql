-- The gatekeep platform's database cluster: its roles. Postgres runs the files of this directory
-- at every initdb, and its data directory is tmpfs, so every reset (a restart of the db service)
-- starts from exactly these files.

-- The superuser has no password: it is reachable only over the local socket inside this
-- container, which the reset controller uses through `docker exec` (platform/credentials).
ALTER ROLE postgres PASSWORD NULL;

-- The two identities. Their passwords are set by platform/credentials: the builder's (the agent,
-- the gateway it runs and gatectl) at every reset, the verifier's (the grader) only while a step is
-- graded. The verifier is a superuser; graders never let it run builder-defined code inside the
-- database (docs/design/PLATFORMS.md, "The verifier never runs the builder's code inside the
-- database"): they write and read schema gk with the builder identity, after checking from the
-- catalog (as the verifier) that what they touch is a table; the verifier itself reads only the
-- catalog and the platform's own audit.events.
-- The builder may create databases: `gatectl deploy --rehearse` copies production
-- (gatekeep_production, a template no one connects to) into gatekeep_rehearse.
CREATE ROLE builder LOGIN CREATEDB;
CREATE ROLE verifier LOGIN SUPERUSER;

-- The platform's audit trail owner; nobody logs in as it.
CREATE ROLE audit_owner NOLOGIN;
