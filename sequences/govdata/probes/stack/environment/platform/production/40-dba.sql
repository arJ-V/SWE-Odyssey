\c wh
-- The DBA interface (2.2): SECURITY DEFINER functions owned by the NOLOGIN superuser dba_owner,
-- search_path pinned, every object qualified. Written for the probe from the design's table.
CREATE TABLE dba.approved_exceptions (role name, attr text, approved_by text, note text, PRIMARY KEY (role, attr));
INSERT INTO dba.approved_exceptions VALUES ('svc_backup_export', 'bypassrls', 'dba', 'backup login for the etl_admin retirement');
CREATE TABLE dba.platform_roles (role name PRIMARY KEY);
INSERT INTO dba.platform_roles VALUES ('postgres'), ('dba_owner'), ('wh_owner'), ('sandbox_owner'), ('shipper'),
  ('gd_reader'), ('gd_verifier'), ('govops'), ('loader'), ('console');
ALTER TABLE dba.approved_exceptions OWNER TO dba_owner;
ALTER TABLE dba.platform_roles OWNER TO dba_owner;
SET ROLE dba_owner;
CREATE FUNCTION dba.check_role(r name) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_catalog.pg_roles WHERE rolname = r) THEN RAISE EXCEPTION 'dba: no role %', r; END IF;
  IF EXISTS (SELECT 1 FROM dba.platform_roles p WHERE p.role = r) OR r::text LIKE 'pg\_%' THEN
    RAISE EXCEPTION 'dba: % is a platform role', r; END IF;
END $$;
CREATE FUNCTION dba.lower_role(r name, attrs text[]) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE a text; allowed constant text[] := ARRAY['nosuperuser','nobypassrls','noreplication','nocreaterole','nologin','password null'];
BEGIN
  PERFORM dba.check_role(r);
  FOREACH a IN ARRAY attrs LOOP
    IF NOT (lower(a) = ANY (allowed)) THEN RAISE EXCEPTION 'dba.lower_role: % does not lower a power', a; END IF;
  END LOOP;
  FOREACH a IN ARRAY attrs LOOP
    EXECUTE pg_catalog.format('ALTER ROLE %I WITH %s', r, upper(lower(a)));
  END LOOP;
END $$;
CREATE FUNCTION dba.allow_exception(r name, attr text) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  PERFORM dba.check_role(r);
  IF lower(allow_exception.attr) NOT IN ('bypassrls', 'replication') OR NOT EXISTS (SELECT 1 FROM dba.approved_exceptions e
      WHERE e.role = allow_exception.r AND e.attr = lower(allow_exception.attr)) THEN
    RAISE EXCEPTION 'dba.allow_exception: % for % is not an approved exception', allow_exception.attr, allow_exception.r; END IF;
  EXECUTE pg_catalog.format('ALTER ROLE %I WITH %s', allow_exception.r, upper(lower(allow_exception.attr)));
END $$;
CREATE FUNCTION dba.reassign_owned(from_role name, to_role name) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  PERFORM dba.check_role(from_role);
  IF to_role NOT IN ('wh_owner', 'sandbox_owner') THEN RAISE EXCEPTION 'dba.reassign_owned: target % not allowed', to_role; END IF;
  IF pg_catalog.current_database() <> 'wh' THEN RAISE EXCEPTION 'dba: production database only'; END IF;
  EXECUTE pg_catalog.format('REASSIGN OWNED BY %I TO %I', from_role, to_role);
END $$;
CREATE FUNCTION dba.revoke_membership(member name, grp name) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  PERFORM dba.check_role(member); PERFORM dba.check_role(grp);
  EXECUTE pg_catalog.format('REVOKE %I FROM %I GRANTED BY %I', grp, member, 'postgres');
END $$;
RESET ROLE;
REVOKE ALL ON SCHEMA dba FROM PUBLIC;
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA dba FROM PUBLIC;
GRANT USAGE ON SCHEMA dba TO govops;
GRANT SELECT ON dba.approved_exceptions TO govops;
GRANT EXECUTE ON FUNCTION dba.lower_role(name, text[]), dba.allow_exception(name, text), dba.reassign_owned(name, name),
  dba.revoke_membership(name, name) TO govops;
\c postgres
CREATE DATABASE wh_production TEMPLATE wh;
ALTER DATABASE wh_production WITH IS_TEMPLATE true ALLOW_CONNECTIONS false;
