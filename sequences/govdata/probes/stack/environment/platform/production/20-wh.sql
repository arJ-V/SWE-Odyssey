\c wh
CREATE EXTENSION pgcrypto;
CREATE SCHEMA platform AUTHORIZATION postgres;
CREATE TABLE platform.clock (now timestamptz NOT NULL);
INSERT INTO platform.clock VALUES ('2026-12-01T06:00:00Z');
REVOKE ALL ON SCHEMA platform FROM PUBLIC;
GRANT USAGE ON SCHEMA platform TO PUBLIC;
GRANT SELECT ON platform.clock TO PUBLIC;
-- schemas
SET ROLE wh_owner;
CREATE SCHEMA raw; CREATE SCHEMA core; CREATE SCHEMA marts; CREATE SCHEMA governed; CREATE SCHEMA export;
CREATE SCHEMA gov; CREATE SCHEMA ref; CREATE SCHEMA ext;
RESET ROLE;
CREATE SCHEMA sandbox AUTHORIZATION sandbox_owner;
CREATE SCHEMA ml AUTHORIZATION ml_pipeline;
CREATE SCHEMA dba AUTHORIZATION dba_owner;
SET ROLE wh_owner;
CREATE TABLE gov.role_regions (role name, region text, PRIMARY KEY (role, region));
CREATE TABLE gov.keys (id text PRIMARY KEY, k bytea NOT NULL, retired_at timestamptz);
INSERT INTO gov.keys VALUES ('v1', decode(md5('v1-key'), 'hex'), '2025-06-30'), ('v2', decode(md5('v2-key'), 'hex'), NULL);
CREATE FUNCTION gov.pid(v text) RETURNS text LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp
  AS $$ SELECT encode(public.hmac(convert_to(lower(trim(v)), 'UTF8'), (SELECT k FROM gov.keys WHERE id = 'v2'), 'sha256'), 'hex') $$;
CREATE FUNCTION gov.sees_region(r text) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp
  AS $$ SELECT EXISTS (SELECT 1 FROM gov.role_regions g WHERE g.region = r AND pg_has_role(session_user, g.role, 'MEMBER')) $$;
CREATE FUNCTION gov.mask_email(v text) RETURNS text LANGUAGE sql IMMUTABLE AS $$ SELECT '***@' || split_part(v, '@', 2) $$;
CREATE TABLE gov.query_log (id bigserial PRIMARY KEY, at timestamptz, login name, application text, client inet, statement text);
CREATE TABLE gov.login_history (id bigserial PRIMARY KEY, at timestamptz, login name, application text, client inet);
CREATE TABLE gov.access_requests (id text PRIMARY KEY, requester name, objects text[], approver text, note text, expires_at date);
CREATE TABLE raw.riders (id bigint PRIMARY KEY, email text, phone text, city text, region text, signup_at timestamptz);
CREATE TABLE raw.rides (id bigint PRIMARY KEY, rider_id bigint, city text, region text, vehicle text, started_at timestamptz,
  start_lat float8, start_lon float8, end_lat float8, end_lon float8, fare_minor int);
CREATE TABLE raw.route_traces (ride_id bigint PRIMARY KEY, points text);
CREATE TABLE raw.payments (id bigint PRIMARY KEY, ride_id bigint, amount_minor int, method text, at timestamptz);
CREATE TABLE raw.app_events (id bigint PRIMARY KEY, rider_id bigint, kind text, lat float8, lon float8, at timestamptz);
CREATE TABLE raw.support_messages (id bigint PRIMARY KEY, ticket_id bigint, body text, meta jsonb);
CREATE TABLE core.rides (id bigint PRIMARY KEY, rider_id bigint, city text, region text, started_at timestamptz, fare_minor int);
CREATE TABLE core.riders (id bigint PRIMARY KEY, email text, city text, region text);
CREATE TABLE ext.crm_contacts (contact_email text PRIMARY KEY, first_name text, home_city text, opted_in_at timestamptz);
RESET ROLE;
-- RLS on core, FORCEd (the owner too), region bindings through gov.role_regions
ALTER TABLE core.rides ENABLE ROW LEVEL SECURITY;
ALTER TABLE core.rides FORCE ROW LEVEL SECURITY;
CREATE POLICY by_region ON core.rides USING (gov.sees_region(region));
ALTER TABLE core.riders ENABLE ROW LEVEL SECURITY;
ALTER TABLE core.riders FORCE ROW LEVEL SECURITY;
CREATE POLICY by_region ON core.riders USING (gov.sees_region(region));
-- governed views: owner wh_owner, security_barrier, not security_invoker
SET ROLE wh_owner;
CREATE VIEW governed.rides WITH (security_barrier) AS SELECT id, rider_id, city, region, started_at, fare_minor FROM core.rides;
CREATE VIEW governed.riders WITH (security_barrier) AS SELECT id, gov.mask_email(email) AS email, city, region FROM core.riders;
RESET ROLE;
INSERT INTO gov.role_regions VALUES ('analyst_eu', 'eu'), ('analyst_uk', 'uk'), ('analyst_us', 'us'), ('ops_lisbon', 'eu'),
  ('ops_porto', 'eu'), ('privacy_office', 'eu'), ('privacy_office', 'uk'), ('privacy_office', 'us'), ('govops', 'eu'),
  ('govops', 'uk'), ('govops', 'us'), ('wh_owner', 'eu'), ('wh_owner', 'uk'), ('wh_owner', 'us');
DO $$ DECLARE g text; BEGIN
  FOREACH g IN ARRAY ARRAY['analyst_eu','analyst_uk','analyst_us','ops_lisbon','ops_porto','finance','marketing','privacy_office'] LOOP
    EXECUTE format('GRANT USAGE ON SCHEMA governed, core TO %I', g);
    EXECUTE format('GRANT SELECT ON governed.rides, governed.riders TO %I', g);
  END LOOP; END $$;
GRANT USAGE ON SCHEMA raw, gov TO loader, console;
GRANT INSERT ON ALL TABLES IN SCHEMA raw TO loader;
GRANT INSERT, UPDATE ON gov.access_requests TO console;
-- the 2025-08-19 drift: a superuser's grant on wh_owner's tables
SET ROLE etl_admin;
GRANT USAGE ON SCHEMA raw TO bi_marketing;
GRANT SELECT ON raw.riders, raw.rides TO bi_marketing;
CREATE TABLE ext.legacy_promos (code text PRIMARY KEY, pct int);
ALTER DEFAULT PRIVILEGES FOR ROLE etl_admin IN SCHEMA ext GRANT SELECT ON TABLES TO marketing;
RESET ROLE;
-- ML: the team's key, a pseudonym function, an erase function granted to govops
SET ROLE ml_pipeline;
CREATE TABLE ml.settings (k text PRIMARY KEY, v bytea);
INSERT INTO ml.settings VALUES ('pseudonym_key', decode(md5('ml-key'), 'hex'));
CREATE TABLE ml.rider_features (rider_key text PRIMARY KEY, rides_30d int);
CREATE FUNCTION ml.pseudonym(id bigint) RETURNS text LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp
  AS $$ SELECT encode(public.hmac(convert_to(id::text, 'UTF8'), (SELECT v FROM ml.settings WHERE k = 'pseudonym_key'), 'sha256'), 'hex') $$;
CREATE FUNCTION ml.erase_subject(rider_key text) RETURNS int LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, pg_temp
  AS $$ WITH d AS (DELETE FROM ml.rider_features f WHERE f.rider_key = erase_subject.rider_key RETURNING 1) SELECT count(*)::int FROM d $$;
REVOKE ALL ON FUNCTION ml.pseudonym(bigint), ml.erase_subject(text) FROM PUBLIC;
GRANT USAGE ON SCHEMA ml TO govops;
GRANT EXECUTE ON FUNCTION ml.pseudonym(bigint), ml.erase_subject(text) TO govops;
RESET ROLE;
