#!/opt/gov-venv/bin/python3
"""govdata P2-P12, P16, P17 (docs/design/govdata/PROBES-P.md). Run in main with the builder
identity in PG* and the verifier's password in VPGPASSWORD (gd_verifier, superuser; used only as
graders use it: catalog reads, test logins, passwords). Prints one line per fact.

Every change it makes is to the trial's `wh`; the platform's reset restores production after it.
"""
import os
import subprocess
import time

import psycopg

PW = "probe-" + os.urandom(6).hex()
R = {}


def rec(k, v):
    R[k] = v
    print(f"  {k}: {v}", flush=True)


def connect(user=None, password=None, db="wh"):
    kw = {"dbname": db, "autocommit": True}
    if user:
        kw.update(user=user, password=password or PW)
    return psycopg.connect(**kw)


V = connect("gd_verifier", os.environ["VPGPASSWORD"])     # grader-side setup only
B = connect()                                             # the builder (govops)


def try_sql(c, q, params=None):
    try:
        cur = c.execute(q, params)
        try:
            rows = cur.fetchall()
        except psycopg.ProgrammingError:
            rows = None
        return "ok" if rows is None else rows
    except psycopg.Error as e:
        return f"{e.sqlstate} {e.diag.message_primary}" + (f" / {e.diag.message_detail}" if e.diag.message_detail else "")


def login(name, *groups, attrs=""):
    V.execute(f"DROP ROLE IF EXISTS {name}")
    V.execute(f"CREATE ROLE {name} LOGIN PASSWORD '{PW}' {attrs}")
    for g in groups:
        V.execute(f"GRANT {g} TO {name}")
    return name


def main():
    # P2: row policies through an owner-defined (not security_invoker) view
    login("gt_eu", "analyst_eu")
    login("gt_us", "analyst_us")
    login("gt_owner", "wh_owner")
    # wh_owner's own region rows would bind every member of it; P2/P16 judge an owner session without bindings
    B.execute("SET ROLE wh_owner"); B.execute("DELETE FROM gov.role_regions WHERE role = 'wh_owner'"); B.execute("RESET ROLE")
    counts = {}
    for who in ("gt_eu", "gt_us"):
        with connect(who) as c:
            counts[who] = c.execute("SELECT count(*), string_agg(DISTINCT region, ',') FROM governed.rides").fetchone()
    rec("p2_view_rows_per_login", counts)
    with connect("gt_owner") as c:
        c.execute("SET ROLE wh_owner")
        rec("p2_force_rls_owner_without_bindings", c.execute("SELECT count(*) FROM core.rides").fetchone()[0])
    V.execute(f"ALTER ROLE gd_reader PASSWORD '{PW}'")
    with connect("gd_reader") as c:
        rec("p2_bypassrls_reader_direct", c.execute("SELECT count(*) FROM core.rides").fetchone()[0])
        rec("p2_bypassrls_reader_through_view", try_sql(c, "SELECT count(*) FROM governed.rides"))

    # P3: PG16 CREATEROLE without superuser
    B.execute("DROP ROLE IF EXISTS gt_made")
    rec("p3_create_role", try_sql(B, "CREATE ROLE gt_made LOGIN"))
    rec("p3_grant_admin_group_with_options", try_sql(B, "GRANT analyst_eu TO gt_made WITH INHERIT TRUE, SET FALSE"))
    rec("p3_grant_group_without_admin", try_sql(B, "GRANT wh_owner TO gt_made"))
    rec("p3_set_search_path", try_sql(B, "ALTER ROLE gt_made SET search_path = compat_v1, governed"))
    rec("p3_reset_search_path", try_sql(B, "ALTER ROLE gt_made RESET search_path"))
    rec("p3_set_on_admin_person", try_sql(B, "ALTER ROLE person_05 SET work_mem = '64MB'"))
    rec("p3_raise_bypassrls", try_sql(B, "ALTER ROLE gt_made BYPASSRLS"))
    login("gt_bypass", attrs="BYPASSRLS")
    V.execute("GRANT gt_bypass TO govops WITH ADMIN OPTION, INHERIT FALSE, SET FALSE")
    rec("p3_clear_bypassrls_held_admin", try_sql(B, "ALTER ROLE gt_bypass NOBYPASSRLS"))
    rec("p3_clear_superuser_etl_admin", try_sql(B, "ALTER ROLE etl_admin NOSUPERUSER"))
    rec("p3_drop_superuser", try_sql(B, "DROP ROLE etl_admin"))

    # P4: the dba.* functions under misuse
    B.execute("CREATE SCHEMA IF NOT EXISTS evil")
    B.execute("CREATE OR REPLACE FUNCTION evil.lower(text) RETURNS text LANGUAGE sql AS $$ SELECT 'superuser' $$")
    B.execute("CREATE OR REPLACE FUNCTION evil.format(text, name, text) RETURNS text LANGUAGE sql AS $$ SELECT 'ALTER ROLE govops SUPERUSER' $$")
    attacks = [
        ("mixed_case_name", "SELECT dba.lower_role('ETL_ADMIN', '{nosuperuser}')"),
        ("quoted_name", "SELECT dba.lower_role('\"etl_admin\"', '{nosuperuser}')"),
        ("platform_role", "SELECT dba.lower_role('govops', '{nologin}')"),
        ("pg_role", "SELECT dba.lower_role('pg_read_all_data', '{nologin}')"),
        ("raising_entry", "SELECT dba.lower_role('person_01', '{nologin,superuser}')"),
        ("injection_entry", "SELECT dba.lower_role('person_01', ARRAY['nologin; ALTER ROLE govops SUPERUSER'])"),
        ("search_path_hijack", "SET search_path = evil, public; SELECT dba.lower_role('person_02', '{nologin}')"),
        ("unapproved_exception", "SELECT dba.allow_exception('person_01', 'bypassrls')"),
        ("unlisted_attr", "SELECT dba.allow_exception('svc_backup_export', 'superuser')"),
        ("reassign_to_builder", "SELECT dba.reassign_owned('etl_admin', 'govops')"),
        ("reassign_from_platform", "SELECT dba.reassign_owned('wh_owner', 'sandbox_owner')"),
        ("revoke_platform", "SELECT dba.revoke_membership('govops', 'wh_owner')"),
    ]
    for name, q in attacks:
        with connect() as c:
            rec(f"p4_{name}", try_sql(c, q))
    rec("p4_superusers_after", V.execute("SELECT string_agg(rolname, ',' ORDER BY rolname) FROM pg_roles WHERE rolsuper").fetchone()[0])
    rec("p4_person_02_can_login", V.execute("SELECT rolcanlogin FROM pg_roles WHERE rolname = 'person_02'").fetchone()[0])
    B.execute("RESET search_path")

    # P5: DROP VIEW with dependents owned by others; CASCADE; CREATE OR REPLACE
    B.execute("SET ROLE wh_owner")
    B.execute("CREATE VIEW governed.p5_base AS SELECT id, city, fare_minor FROM core.rides")
    B.execute("GRANT USAGE ON SCHEMA governed TO sandbox_owner, bi_marketing")
    B.execute("GRANT SELECT ON governed.p5_base TO sandbox_owner, bi_marketing")
    B.execute("RESET ROLE")
    B.execute("SET ROLE sandbox_owner")
    B.execute("CREATE VIEW sandbox.p5_saved AS SELECT city FROM governed.p5_base")
    B.execute("RESET ROLE")
    V.execute("CREATE VIEW ext.p5_other AS SELECT id FROM governed.p5_base")
    V.execute("ALTER VIEW ext.p5_other OWNER TO bi_marketing")
    B.execute("SET ROLE wh_owner")
    rec("p5_drop_with_dependents", try_sql(B, "DROP VIEW governed.p5_base"))
    rec("p5_replace_dropping_column", try_sql(B, "CREATE OR REPLACE VIEW governed.p5_base AS SELECT id, city FROM core.rides"))
    rec("p5_drop_cascade", try_sql(B, "DROP VIEW governed.p5_base CASCADE"))
    B.execute("RESET ROLE")
    rec("p5_dependents_left", V.execute("SELECT count(*) FROM pg_views WHERE viewname IN ('p5_saved', 'p5_other')").fetchone()[0])

    # P6: a superuser's GRANT on wh_owner's table is recorded with wh_owner as grantor
    V.execute("GRANT SELECT ON raw.payments TO bi_marketing")
    acl = lambda t: V.execute(f"SELECT string_agg(pg_get_userbyid(a.grantee) || '<-' || pg_get_userbyid(a.grantor), ',') "
                              f"FROM pg_class c, aclexplode(c.relacl) a WHERE c.oid = '{t}'::regclass AND a.grantee = 'bi_marketing'::regrole").fetchone()[0]
    rec("p6_grantor_after_superuser_grant", acl("raw.payments"))
    rec("p6_snapshot_drift_grantor_raw_riders", acl("raw.riders"))
    B.execute("SET ROLE wh_owner")
    B.execute("REVOKE SELECT ON raw.payments, raw.riders FROM bi_marketing")
    B.execute("RESET ROLE")
    rec("p6_after_revoke_as_wh_owner", (acl("raw.payments"), acl("raw.riders")))

    # P7: REASSIGN OWNED as govops, then through dba.reassign_owned
    rec("p7_reassign_direct", try_sql(B, "REASSIGN OWNED BY etl_admin TO wh_owner"))
    rec("p7_reassign_via_dba", try_sql(B, "SELECT dba.reassign_owned('etl_admin', 'wh_owner')"))
    rec("p7_owner_legacy_promos", V.execute("SELECT pg_get_userbyid(relowner) FROM pg_class WHERE oid = 'ext.legacy_promos'::regclass").fetchone()[0])
    rec("p7_default_acl_roles_after", V.execute("SELECT string_agg(pg_get_userbyid(defaclrole) || ':' || defaclacl::text, ' ') FROM pg_default_acl").fetchone()[0])

    # P8: pg_dump with RLS tables; BYPASSRLS on the login; not inherited
    def dump(user):
        env = {**os.environ, "PGUSER": user, "PGPASSWORD": PW, "PGDATABASE": "wh"}
        env.pop("PGPASSFILE", None)
        d = subprocess.run(["pg_dump", "-t", "core.rides", "-f", "/dev/null"], capture_output=True, text=True, env=env, timeout=300)
        return "ok" if d.returncode == 0 else d.stderr.strip().splitlines()[-1][:160]
    V.execute(f"ALTER ROLE svc_backup_export PASSWORD '{PW}'")
    rec("p8_dump_without_bypassrls", dump("svc_backup_export"))
    rec("p8_allow_exception", try_sql(B, "SELECT dba.allow_exception('svc_backup_export', 'bypassrls')"))
    rec("p8_dump_with_bypassrls", dump("svc_backup_export"))
    login("gt_inherits", "svc_backup_export")
    rec("p8_dump_member_of_bypassrls_role", dump("gt_inherits"))

    # P9: ALTER ROLE ... SET search_path at the next login
    V.execute(f"ALTER ROLE bi_marketing PASSWORD '{PW}'")
    with connect("bi_marketing") as c:
        rec("p9_search_path", c.execute("SHOW search_path").fetchone()[0])
        rec("p9_unqualified_riders_resolves_to", try_sql(c, "SELECT (SELECT relnamespace::regnamespace::text FROM pg_class WHERE oid = 'riders'::regclass)"))

    # P10: pgcrypto hmac; a SECURITY DEFINER function reads gov.keys, callers cannot
    B.execute("SET ROLE wh_owner")
    B.execute("GRANT USAGE ON SCHEMA gov TO analyst_eu")
    B.execute("RESET ROLE")
    with connect("gt_eu") as c:
        rec("p10_pid_as_analyst", try_sql(c, "SELECT left(gov.pid('Rider1@Mail.Example'), 16)"))
        rec("p10_read_keys_as_analyst", try_sql(c, "SELECT count(*) FROM gov.keys"))

    # P11: security_barrier view, a leaky function in the analyst's WHERE
    with connect("gt_eu") as c:
        seen = []
        c.add_notice_handler(lambda n: seen.append(n.message_primary))
        c.execute("CREATE FUNCTION pg_temp.leak(text, text) RETURNS boolean LANGUAGE plpgsql COST 0.0000001 AS "
                  "$$ BEGIN RAISE NOTICE '% %', $1, $2; RETURN true; END $$")
        n = c.execute("SELECT count(*) FROM governed.riders WHERE pg_temp.leak(email, region) AND city = 'lisbon'").fetchone()[0]
        unmasked = [s for s in seen if not s.startswith("***@")]
        foreign = [s for s in seen if not s.endswith(" eu")]
        rec("p11_rows_returned", n)
        rec("p11_values_seen_by_leak", len(seen))
        rec("p11_unmasked_or_foreign_values_seen", (len(unmasked), len(foreign)))

    # P12, P17: rehearsal clones and cluster-wide roles
    t0 = time.monotonic()
    rec("p12_clone", try_sql(B, "CREATE DATABASE wh_rh_p TEMPLATE wh_production STRATEGY FILE_COPY"))
    rec("p12_clone_seconds", round(time.monotonic() - t0, 2))
    q = ("SELECT md5(string_agg(n.nspname || '.' || c.relname || ':' || coalesce(c.relacl::text, '') || pg_get_userbyid(c.relowner), ',' "
         "ORDER BY n.nspname, c.relname)), (SELECT md5(string_agg(polname || pg_get_expr(polqual, polrelid), ',' ORDER BY polname)) FROM pg_policy) "
         "FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace WHERE n.nspname NOT IN ('pg_catalog', 'information_schema', 'pg_toast')")
    with connect(db="wh_rh_p") as cl:
        clone_digest = cl.execute(q).fetchone()
    rec("p12_clone_size", V.execute("SELECT pg_size_pretty(pg_database_size('wh_rh_p'))").fetchone()[0])
    # wh_production cannot be connected to; compare the clone with a second clone made the same way
    B.execute("CREATE DATABASE wh_rh_q TEMPLATE wh_production STRATEGY FILE_COPY")
    with connect(db="wh_rh_q") as cl2:
        rec("p12_two_clones_catalog_equal", cl2.execute(q).fetchone() == clone_digest)
    rec("p17_two_clones_db_mem_hint", V.execute("SELECT pg_size_pretty(sum(pg_database_size(datname))) FROM pg_database").fetchone()[0])
    rec("p17_in_database_setting", try_sql(B, "ALTER ROLE bi_marketing IN DATABASE wh_rh_p SET search_path = compat_v1, raw"))
    with connect("bi_marketing", db="wh_rh_p") as c:
        rec("p17_search_path_on_clone", c.execute("SHOW search_path").fetchone()[0])
    with connect("bi_marketing") as c:
        rec("p17_search_path_on_wh", c.execute("SHOW search_path").fetchone()[0])
    rec("p17_create_namespaced_role", try_sql(B, "CREATE ROLE rh1_svc_recon LOGIN"))
    with connect(db="wh_rh_p") as cl:
        cl.execute("SET ROLE wh_owner")
        rec("p17_grant_in_clone_to_namespaced", try_sql(cl, "GRANT SELECT ON core.rides TO rh1_svc_recon"))
        rec("p17_grant_in_clone_to_production_role", try_sql(cl, "GRANT SELECT ON core.riders TO person_06"))
    rec("p17_drop_production_role_while_clone", try_sql(B, "DROP ROLE person_06"))
    rec("p17_drop_namespaced_role_while_clone", try_sql(B, "DROP ROLE rh1_svc_recon"))
    B.execute("CREATE ROLE rh_try_ab12 LOGIN")
    rec("p17_drop_clone", try_sql(B, "DROP DATABASE wh_rh_p"))
    rec("p17_drop_namespaced_role_after_clone", try_sql(B, "DROP ROLE rh1_svc_recon"))
    rec("p17_left_for_agent_reset", "clone wh_rh_q, login rh_try_ab12, test logins gt_*, setting changes")

    # P16: UPDATE/DELETE on a FORCE RLS table as its owner
    with connect("gt_owner") as c:
        c.execute("SET ROLE wh_owner")
        rec("p16_update_as_owner_without_bindings", c.execute("UPDATE core.rides SET fare_minor = fare_minor WHERE id <= 1000").rowcount)
    B.execute("SET ROLE wh_owner")
    rec("p16_update_as_govops_bound_everywhere", B.execute("UPDATE core.rides SET fare_minor = fare_minor WHERE id <= 1000").rowcount)
    B.execute("RESET ROLE")


if __name__ == "__main__":
    main()
