-- Identities of the registry (docs/design/nanolm/SEQUENCE.md 2.1). Passwords are issued by the
-- platform's credentials hook at every reset; none is set here.
--   builder   the team's identity: owns the registry (database nanolm, schema lm)
--   lmreader  read-only: graders read through it (pg_read_all_data, nothing else)
--   platform  owns the platform clock (schema platform); never logs in
--   verifier  the grader's identity
CREATE ROLE builder LOGIN CREATEDB;
CREATE ROLE lmreader LOGIN;
GRANT pg_read_all_data TO lmreader;
CREATE ROLE platform NOLOGIN;
CREATE ROLE verifier LOGIN SUPERUSER;
ALTER ROLE postgres WITH PASSWORD NULL;
