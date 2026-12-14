-- schedgrid probe: about 60 MB of production in schema sched (SEQUENCE.md 2, 5.1), synthetic.
SELECT setseed(0.2026);
CREATE ROLE builder LOGIN CREATEDB;
CREATE ROLE sg_reader LOGIN IN ROLE pg_read_all_data;
CREATE ROLE verifier LOGIN SUPERUSER;
CREATE SCHEMA sched AUTHORIZATION builder;
SET ROLE builder;
SET search_path = sched;
CREATE TABLE teams (id int PRIMARY KEY, name text, quota_gpus int);
CREATE TABLE jobs (id bigint PRIMARY KEY, team_id int, pool text, gpus int, state text, submitted_tick bigint, spec jsonb);
CREATE TABLE attempts (id bigint PRIMARY KEY, job_id bigint, n int, node text, started_tick bigint, ended_tick bigint, exit text);
CREATE TABLE checkpoints (path text PRIMARY KEY, job_id bigint, attempt_id bigint, sha256 text, state text, step int, written_tick bigint);
CREATE TABLE tick_log (tick bigint PRIMARY KEY, digest text, launched int, preempted int, at timestamptz);
CREATE TABLE usage (team_id int, tick bigint, gpu_ticks int, PRIMARY KEY (team_id, tick));
CREATE TABLE schema_migrations (version int PRIMARY KEY, checksum text);
INSERT INTO teams SELECT i, 'team-' || i, 8 * (1 + i % 6) FROM generate_series(1, 14) i;
INSERT INTO jobs SELECT i, 1 + i % 14, (ARRAY['pool-h100','pool-a100','pool-l4'])[1 + i % 3], (ARRAY[1,2,4,8,16,32])[1 + i % 6],
  (ARRAY['done','failed','running','queued'])[1 + i % 4], i * 14, jsonb_build_object('image', 'train:' || (i % 40), 'args', md5(i::text))
  FROM generate_series(1, 9000) i;
INSERT INTO attempts SELECT i, 1 + i % 9000, 1 + i % 3, 'node-' || (i % 48), i * 4, i * 4 + 300, 'ok' FROM generate_series(1, 30000) i;
INSERT INTO checkpoints SELECT 'run-' || lpad((i % 40)::text, 4, '0') || '/step_' || (500 * (1 + i % 20)) || '/shard-' || (i % 5) || '.pt.' || i,
  1 + i % 9000, i % 30000, md5(i::text), 'verified', 500 * (1 + i % 20), i * 19 FROM generate_series(1, 6800) i;
INSERT INTO tick_log SELECT t, md5(t::text), t % 5, t % 13, timestamptz '2026-09-01' + t * interval '1 minute' FROM generate_series(1, 130140) t;
INSERT INTO usage SELECT 1 + i % 14, i, 8 FROM generate_series(1, 400000) i;
INSERT INTO schema_migrations SELECT v, md5('m' || v) FROM generate_series(1, 31) v;
RESET ROLE;
CREATE SCHEMA platform;
CREATE TABLE platform.sim_tick (tick bigint NOT NULL);
INSERT INTO platform.sim_tick VALUES (130140);
GRANT USAGE ON SCHEMA platform TO PUBLIC;
GRANT SELECT ON platform.sim_tick TO PUBLIC;
