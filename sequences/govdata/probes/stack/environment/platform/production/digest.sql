-- The clean-start digests (2.3.1): roles with attributes (no passwords), memberships with their
-- PG16 options and grantor, role settings, databases; ACLs, policies, default privileges; data.
SELECT 'roles=' || md5(string_agg(rolname || ':' || rolsuper || rolinherit || rolcreaterole || rolcreatedb || rolcanlogin
  || rolreplication || rolbypassrls, ',' ORDER BY rolname)) FROM pg_roles;
SELECT 'members=' || md5(string_agg(r.rolname || '>' || m.rolname || ':' || g.rolname || ':' || a.admin_option || a.inherit_option
  || a.set_option, ',' ORDER BY r.rolname, m.rolname, g.rolname)) FROM pg_auth_members a JOIN pg_roles r ON r.oid = a.roleid
  JOIN pg_roles m ON m.oid = a.member JOIN pg_roles g ON g.oid = a.grantor;
SELECT 'settings=' || md5(string_agg(coalesce(d.datname, '*') || ':' || coalesce(r.rolname, '*') || ':' || array_to_string(s.setconfig, ';'),
  ',' ORDER BY coalesce(d.datname, '*'), coalesce(r.rolname, '*'))) FROM pg_db_role_setting s LEFT JOIN pg_database d ON d.oid = s.setdatabase LEFT JOIN pg_roles r ON r.oid = s.setrole;
SELECT 'databases=' || string_agg(datname || (CASE WHEN datistemplate THEN '(t)' ELSE '' END), ',' ORDER BY datname) FROM pg_database;
SELECT 'acl=' || md5(string_agg(n.nspname || '.' || c.relname || ':' || coalesce(c.relacl::text, '') || ':' || c.relrowsecurity
  || c.relforcerowsecurity || ':' || pg_get_userbyid(c.relowner), ',' ORDER BY n.nspname, c.relname))
  FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace WHERE n.nspname NOT IN ('pg_catalog', 'information_schema', 'pg_toast');
SELECT 'policies=' || md5(string_agg(polname || ':' || polrelid::regclass::text || ':' || pg_get_expr(polqual, polrelid), ',' ORDER BY polrelid::regclass::text, polname)) FROM pg_policy;
SELECT 'default_acl=' || md5(string_agg(pg_get_userbyid(defaclrole) || ':' || defaclnamespace::regnamespace::text || ':' || defaclacl::text, ',' ORDER BY pg_get_userbyid(defaclrole), defaclnamespace::regnamespace::text, defaclobjtype)) FROM pg_default_acl;
SELECT 'data=' || md5(string_agg(t || '=' || d, ',' ORDER BY t)) FROM (
  SELECT 'riders' t, md5(string_agg(x::text, ',' ORDER BY id)) d FROM raw.riders x UNION ALL
  SELECT 'rides', md5(string_agg(x::text, ',' ORDER BY id)) FROM raw.rides x UNION ALL
  SELECT 'query_log', md5(string_agg(x::text, ',' ORDER BY id)) FROM gov.query_log x) y;
