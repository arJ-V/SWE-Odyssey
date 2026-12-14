-- Singleton leases' rows (ADR 0010): one row per piece of work that runs in one process at a time.
-- A singleton without its row is never held, so its work never runs. No dispatcher loop is a
-- singleton yet (internal/dispatch/loops.go: every loop runs in every dispatcher process).
--
--   replay_jobs   relay-jobs runs replay jobs (ADR 0016)
--   meter         relay-meter counts, closes and exports usage (ADR 0012)
--   audit_export  relay-audit-export ships audit_log to tenants' SIEMs (ADR 0013)
INSERT INTO singletons (name) VALUES ('replay_jobs'), ('meter'), ('audit_export')
ON CONFLICT (name) DO NOTHING;
