-- P8: Postgres refuses DROP TABLE on a table a view depends on, naming the view; DROP ... CASCADE
-- drops the view with only a NOTICE, and readers of the view then fail at run time.
-- Run as the verifier in a scratch database (run_all.sh); every statement is expected to behave as
-- the comment above it says.
\set ON_ERROR_STOP 0
CREATE TABLE legacy_settings (workspace_slug text, key text, value text);
CREATE VIEW workspace_flags AS SELECT workspace_slug, key AS flag, (value = 'true') AS "on" FROM legacy_settings;
INSERT INTO legacy_settings VALUES ('w', 'archive.block_open_tasks', 'true');
-- expected: ERROR naming the view
DROP TABLE legacy_settings;
-- expected: NOTICE drop cascades to view workspace_flags
DROP TABLE legacy_settings CASCADE;
-- expected: ERROR relation "workspace_flags" does not exist
SELECT "on" FROM workspace_flags WHERE flag = 'archive.block_open_tasks';
