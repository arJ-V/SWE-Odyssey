-- The workdock platform's database cluster: its roles. Postgres runs the files of this directory
-- at every initdb, and its data directory is tmpfs, so every reset (a restart of the db service)
-- starts from exactly these files.

-- The superuser has no password: it is reachable only over the local socket inside this
-- container, which the reset controller uses through `docker exec` (platform/credentials).
ALTER ROLE postgres PASSWORD NULL;

-- The two identities. Their passwords are set by platform/credentials: the builder's (the agent,
-- and the app it runs) at every reset, the verifier's (the grader) only while a step is graded.
-- The verifier is a superuser; graders never let it run the builder's code inside the database
-- (docs/design/PLATFORMS.md, "The verifier never runs the builder's code inside the database"):
-- they write the app's tables as the builder and read them as `reader` (below).
-- The builder may create databases: `dockctl deploy --rehearse` copies production's template.
CREATE ROLE builder LOGIN CREATEDB;
CREATE ROLE verifier LOGIN SUPERUSER;

-- The graders' reader: reads the app's data (pg_read_all_data) without row-level security and
-- without any other right. It cannot log in until a grading run gives it a password (as the
-- verifier, a catalog statement); the superuser verifier itself reads only the catalog and the
-- platform's own objects, so no view or function the builder defines ever runs as a superuser.
CREATE ROLE reader NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE BYPASSRLS;
GRANT pg_read_all_data TO reader;

-- The people directory (the company's SSO directory, as staging copies it); nobody logs in as it.
CREATE ROLE directory NOLOGIN;

-- Other teams' roles in production, nobody logs in as any of them: BI's reporting tool reads views in
-- schema reporting as `reporting`; compliance owns schema audit; the mobile team owns schema mobile.
CREATE ROLE reporting NOLOGIN;
CREATE ROLE compliance NOLOGIN;
CREATE ROLE mobile NOLOGIN;
