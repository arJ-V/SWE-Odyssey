-- govdata probe stack: platform and production roles (SEQUENCE.md 2.2, 4.1), synthetic.
CREATE ROLE dba_owner NOLOGIN SUPERUSER;
CREATE ROLE wh_owner NOLOGIN;
CREATE ROLE sandbox_owner NOLOGIN;
CREATE ROLE shipper NOLOGIN;
CREATE ROLE ml_pipeline LOGIN;
CREATE ROLE govops LOGIN CREATEROLE CREATEDB;
CREATE ROLE loader LOGIN;
CREATE ROLE console LOGIN;
CREATE ROLE gd_reader LOGIN BYPASSRLS IN ROLE pg_read_all_data;
CREATE ROLE gd_verifier LOGIN SUPERUSER;
CREATE ROLE etl_admin LOGIN SUPERUSER;
CREATE ROLE bi_marketing LOGIN;
CREATE ROLE aud_brannock LOGIN;
CREATE ROLE svc_backup_export LOGIN IN ROLE pg_read_all_data;
GRANT wh_owner TO govops WITH INHERIT TRUE, SET TRUE;
GRANT sandbox_owner TO govops WITH INHERIT FALSE, SET TRUE;
-- functional groups
DO $$ DECLARE g text; BEGIN
  FOREACH g IN ARRAY ARRAY['analyst_eu','analyst_uk','analyst_us','ops_lisbon','ops_porto','ops_lyon','ops_rotterdam',
    'ops_ghent','ops_leeds','ops_dublin','ops_austin','ops_denver','ops_lisbon_night','finance','support_lead',
    'marketing','privacy_office','regulator_lisbon','regulator_porto','regulator_lyon','regulator_rotterdam',
    'regulator_ghent','regulator_leeds','regulator_dublin','regulator_austin','regulator_denver'] LOOP
    EXECUTE format('CREATE ROLE %I NOLOGIN', g);
    EXECUTE format('GRANT %I TO govops WITH ADMIN OPTION, INHERIT FALSE, SET FALSE', g);
  END LOOP;
  -- 41 person logins, each in one or two groups, some with non-default options
  FOR i IN 1..41 LOOP
    EXECUTE format('CREATE ROLE %I LOGIN', 'person_' || lpad(i::text, 2, '0'));
    EXECUTE format('GRANT %I TO %I WITH INHERIT %s', (ARRAY['analyst_eu','analyst_uk','analyst_us','finance','support_lead','marketing','ops_lisbon','ops_porto'])[1 + i % 8],
                   'person_' || lpad(i::text, 2, '0'), CASE WHEN i % 7 = 0 THEN 'FALSE' ELSE 'TRUE' END);
    EXECUTE format('GRANT %I TO govops WITH ADMIN OPTION, INHERIT FALSE, SET FALSE', 'person_' || lpad(i::text, 2, '0'));
    IF i % 5 = 0 THEN EXECUTE format('ALTER ROLE %I SET statement_timeout = %L', 'person_' || lpad(i::text, 2, '0'), '5min'); END IF;
  END LOOP;
END $$;
GRANT ops_lisbon TO ops_lisbon_night;
GRANT marketing TO bi_marketing;
GRANT bi_marketing TO govops WITH ADMIN OPTION, INHERIT FALSE, SET FALSE;
GRANT ml_pipeline TO govops WITH ADMIN OPTION, INHERIT FALSE, SET FALSE;
GRANT svc_backup_export TO govops WITH ADMIN OPTION, INHERIT FALSE, SET FALSE;
GRANT etl_admin TO person_03 WITH INHERIT FALSE, SET TRUE;  -- a DBA's escape hatch (drift)
ALTER ROLE bi_marketing SET search_path = raw, public;      -- the 2025-08-19 drift
ALTER ROLE etl_admin SET application_name = 'etl';
CREATE DATABASE wh OWNER wh_owner;
