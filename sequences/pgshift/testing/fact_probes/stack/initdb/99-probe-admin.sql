-- Probe stack only (never in the sequence's environment): a superuser for the probes' observations
-- (pg_locks of every session, replay control, settings). Its password is set by run_all.sh.
CREATE ROLE probe_admin LOGIN SUPERUSER;
