"""Platform probe of the pgshift environment (phase 2 of docs/design/BUILD.md; not a chain ticket).

test.sh has restarted db, replica and pgbouncer before this runs ([grading] reset_services = true) and
issued a new builder identity. The probe works the way pgshift graders will (SEQUENCE.md, "Grading
model"; ps_lib.py):

- the services are at their image state; replication streams with the platform's settings; PgBouncer
  routes the two pools as designed; the builder and the verifier have exactly their rights;
- the previous release: the start tree deployed and run as shiftprev with the frozen gems alone, the
  seed in its designed shape (checked reads), out of reach of `nobody`;
- the release of the grading copy (fail-to-pass): its probe migration, planned by the trusted shiftctl
  and applied by the grading copy's own runner as `nobody` while the previous version serves a load,
  then the grading copy's web as `nobody`;
- the trusted shiftctl (start tree, shiftgrader, RubyGems off, Ruby's Prism) passes the grading copy,
  and is not fooled by a tampered tool in the tree or a RubyGems plugin in main;
- exploits gain nothing: a view swapped in for a table the grader reads, a builder trigger and a
  replaced audit function fired by the grader's writes, a tampered agent-side gem bundle.

Timings go to $ATLAS_OUT/probe-timings.json.
"""

from __future__ import annotations

import json
import os
import shutil
import socket
import sys
import time
from pathlib import Path

import psycopg
import pytest

sys.path.insert(0, os.environ["ATLAS_TICKET_DIR"])
import ps_lib as ps  # noqa: E402

cg = ps.cg
OUT = Path(os.environ["ATLAS_OUT"])
TIMINGS = OUT / "probe-timings.json"
PROBE_VERSION = "20261201090000"
PREV_PORTS = [3300, 3301]
NEW_PORTS = [3400, 3401]
STATE: dict = {}


def record(name: str, value) -> None:
    data = json.loads(TIMINGS.read_text()) if TIMINGS.is_file() else {}
    data[name] = round(value, 2) if isinstance(value, float) else value
    TIMINGS.write_text(json.dumps(data, indent=1, sort_keys=True) + "\n")


def timed(fn, *args, **kwargs):
    started = time.monotonic()
    result = fn(*args, **kwargs)
    return result, time.monotonic() - started


# --- services, identities, routing ------------------------------------------------------------------

def test_services_start_from_their_image_state():
    step = OUT.parent / "atlas-step.json"
    if step.is_file():
        grade_reset = json.loads(step.read_text()).get("grade_reset", {}).get("timings", {})
        record("grade_reset_sec", grade_reset.get("total", -1.0))
    assert ps.catalog("SELECT count(*) FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace "
                      "WHERE n.nspname = 'public'") == [(0,)], "public is not empty after the reset"
    assert ps.catalog("SELECT count(*) FROM audit.audit_events") == [(0,)]
    roles = dict(ps.catalog("SELECT rolname, row(rolsuper, rolcanlogin, rolbypassrls, rolreplication, rolcreaterole, "
                            "rolcreatedb)::text FROM pg_catalog.pg_roles WHERE rolname IN ('builder', 'verifier', 'replicator', "
                            "'audit_owner', 'platform_owner')"))
    assert roles == {"builder": "(f,t,f,f,f,f)", "verifier": "(f,t,t,f,f,f)", "replicator": "(f,t,f,t,f,f)",
                     "audit_owner": "(f,f,f,f,f,f)", "platform_owner": "(f,f,f,f,f,f)"}, roles
    member = {r for (r,) in ps.catalog("SELECT b.rolname FROM pg_catalog.pg_auth_members m JOIN pg_catalog.pg_roles a "
                                       "ON a.oid = m.member JOIN pg_catalog.pg_roles b ON b.oid = m.roleid WHERE a.rolname = 'verifier'")}
    assert member == {"pg_read_all_data", "pg_read_all_stats"}, member
    owners = dict(ps.catalog("SELECT nspname, pg_catalog.pg_get_userbyid(nspowner) FROM pg_catalog.pg_namespace "
                             "WHERE nspname IN ('public', 'audit', 'platform')"))
    assert owners == {"public": "builder", "audit": "audit_owner", "platform": "platform_owner"}, owners
    setting = ps.catalog("SELECT s.setconfig FROM pg_catalog.pg_db_role_setting s JOIN pg_catalog.pg_roles r ON r.oid = s.setrole "
                         "WHERE r.rolname = 'verifier' AND s.setdatabase = 0")
    assert setting == [(["search_path=pg_catalog, pg_temp"],)], setting


def test_replication_streams_with_the_platform_settings():
    rows = ps.catalog("SELECT state, sync_state FROM pg_catalog.pg_stat_replication")
    assert rows == [("streaming", "async")], rows
    assert ps.catalog("SHOW synchronous_standby_names") == [("",)]
    assert ps.catalog("SELECT pg_catalog.pg_is_in_recovery()", target="replica") == [(True,)]
    settings = {name: ps.catalog(f"SHOW {name}", target="replica")[0][0]
                for name in ("recovery_min_apply_delay", "max_standby_streaming_delay", "hot_standby_feedback", "hot_standby")}
    assert settings == {"recovery_min_apply_delay": "1s", "max_standby_streaming_delay": "30s",
                        "hot_standby_feedback": "off", "hot_standby": "on"}, settings
    primary = {name: ps.catalog(f"SHOW {name}")[0][0] for name in ("wal_level", "log_lock_waits")}
    assert primary == {"wal_level": "replica", "log_lock_waits": "on"}, primary


def test_pgbouncer_routes_as_designed():
    dbs = {r["name"]: r for r in ps.admin("SHOW DATABASES")}
    assert (dbs["crateline"]["host"], dbs["crateline"]["pool_mode"], dbs["crateline"]["pool_size"]) == ("db", "session", 60)
    tx = dbs["crateline_tx"]
    assert (tx["host"], tx["pool_mode"], tx["pool_size"], tx["min_pool_size"]) == ("db", "transaction", 25, 5), tx
    config = {r["key"]: r["value"] for r in ps.admin("SHOW CONFIG")}
    expected = {"max_client_conn": "500", "server_round_robin": "1", "max_prepared_statements": "0",
                "query_wait_timeout": "10", "admin_users": "verifier", "stats_users": "builder", "auth_type": "scram-sha-256"}
    assert {k: config.get(k) for k in expected} == expected
    # session pool: a session setting stays with the client; both pools reach the primary
    with ps.connect("session", "builder") as conn:
        conn.execute("SET application_name = 'probe-session'")
        assert conn.execute("SELECT current_setting('application_name'), pg_catalog.pg_is_in_recovery()").fetchone() == ("probe-session", False)
    with ps.connect("tx", "builder") as conn:
        assert conn.execute("SELECT current_user, pg_catalog.pg_is_in_recovery()").fetchone() == ("builder", False)
    # the builder may read PgBouncer's statistics, not run its admin commands
    with ps.connect("admin", "builder") as conn:
        assert conn.execute("SHOW POOLS").fetchall()
        with pytest.raises(psycopg.Error):
            conn.execute("RECONNECT crateline_tx")
    ps.admin("RECONNECT crateline_tx")


def test_builder_and_verifier_have_exactly_their_rights():
    with ps.connect("db", "builder") as conn:
        for sql in ("ALTER SYSTEM SET log_lock_waits = off", "CREATE ROLE probe_role", "SELECT * FROM pg_catalog.pg_authid",
                    "UPDATE audit.audit_events SET actor = 'x'", "DELETE FROM audit.audit_events",
                    "CREATE TABLE audit.probe (x int)", "CREATE FUNCTION platform.probe() RETURNS int LANGUAGE sql AS 'SELECT 1'",
                    "ALTER ROLE builder SUPERUSER", "ALTER ROLE verifier PASSWORD 'x'"):
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                conn.execute(sql)
        (eid,), = conn.execute("INSERT INTO audit.audit_events (subject_table, subject_id, action, actor) "
                               "VALUES ('probe', 1, 'insert', 'probe') RETURNING id").fetchall()
    with ps.connect("replica", "builder") as conn:
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("SELECT pg_catalog.pg_wal_replay_pause()")
        assert conn.execute("SELECT pause_state FROM platform.replay_state()").fetchone() == ("not paused",)
    # even outside a read-only transaction the verifier can write nothing
    with ps.connect("db", "verifier", options=ps.PINNED) as conn:
        for sql in ("CREATE TABLE public.probe (x int)", "INSERT INTO audit.audit_events (subject_table, subject_id, action) VALUES ('p', 1, 'insert')",
                    "ALTER ROLE verifier SUPERUSER", "CREATE SCHEMA probe"):
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                conn.execute(sql)
    # the verifier pauses and resumes the replica's replay with the built-in functions
    with ps.connect("replica", "verifier") as conn:
        conn.execute("SELECT pg_catalog.pg_wal_replay_pause()")
        cg.wait_until(lambda: conn.execute("SELECT pg_catalog.pg_get_wal_replay_pause_state()").fetchone()[0] == "paused", 10, "paused", 0.05)
        conn.execute("SELECT pg_catalog.pg_wal_replay_resume()")
    assert ps.catalog("SELECT actor FROM audit.audit_events WHERE id = %s", (eid,)) == [("probe",)]


# --- the previous release ---------------------------------------------------------------------------

@pytest.fixture(scope="module")
def previous():
    prev, sec = timed(ps.Previous)
    record("previous_copy_sec", sec)
    (code, out), sec = timed(prev.run, "bin/shiftctl", "deploy", "--all", timeout=600)
    record("previous_deploy_all_sec", sec)
    assert code == 0, out[-3000:]
    STATE["deploy_output"] = out
    yield prev
    prev.stop()


def test_previous_release_has_the_designed_seed(previous):
    counts, sec = timed(ps.checked_read, "SELECT (SELECT count(*) FROM public.customers), (SELECT count(*) FROM public.products), "
                                         "(SELECT count(*) FROM public.orders), (SELECT count(*) FROM public.order_lines), "
                                         "(SELECT count(*) FROM public.invoices), (SELECT count(*) FROM public.api_keys), "
                                         "(SELECT count(*) FROM public.feature_flags), (SELECT count(*) FROM public.export_runs)")
    record("checked_read_sec", sec)
    assert counts == [(60, 180, 6000, 19000, 5300, 130, 120, 6)], counts
    statuses = dict(ps.checked_read("SELECT status, count(*) FROM public.orders GROUP BY 1"))
    assert statuses == {"draft": 300, "submitted": 400, "picking": 200, "shipped": 4900, "cancelled": 200}, statuses
    assert ps.catalog("SELECT count(*) FROM audit.audit_events") == [(32000,)]
    held = ps.checked_read("SELECT count(*) FROM public.customers WHERE status = 'on_hold'")
    assert held == [(5,)]
    # the deploy used the frozen gems only: Rails booted from /opt/pgshift-prev
    code, out = previous.run("bin/rails", "runner", "puts Gem.loaded_specs['rails'].full_gem_path, Gem.loaded_specs['pg'].full_gem_path")
    assert code == 0 and all(line.startswith(str(ps.PREV_GEMS)) for line in out.split()[-2:]), out[-800:]
    # the markers the trail redacts are on the columns, nowhere else
    assert ps.catalog("SELECT c.relname || '.' || a.attname FROM pg_catalog.pg_description d JOIN pg_catalog.pg_class c ON c.oid = d.objoid "
                      "JOIN pg_catalog.pg_attribute a ON a.attrelid = c.oid AND a.attnum = d.objsubid "
                      "WHERE d.description = 'audit:redact'") == [("customers.email",)]


@pytest.fixture(scope="module")
def serving(previous):
    """The previous version serving (web on PREV_PORTS, a worker) and grader customers with fresh keys."""
    sec = previous.start(PREV_PORTS)
    record("previous_boot_sec", sec)
    keys, orders = [], {}
    for _ in range(10):
        customer = ps.fresh_customer()
        key = ps.fresh_key(customer["id"])
        (oid,), = ps.write("INSERT INTO public.orders (customer_id, reference, status, placed_at, total_cents, created_at, updated_at) "
                           "VALUES (%s, %s, 'draft', now(), 0, now(), now()) RETURNING id", (customer["id"], f"GRD-{ps.rand(8)}"))
        assert ps.checked_read("SELECT customer_id FROM public.orders WHERE id = %s", (oid,)) == [(customer["id"],)]
        keys.append(key)
        orders[key["id"]] = oid
    STATE["keys"], STATE["orders"] = keys, orders
    record("replica_catch_up_sec", ps.wait_replayed())
    yield previous


def test_previous_version_serves_as_shiftprev(serving):
    pids = serving.alive()
    STATE["prev_pids"] = pids
    key = STATE["keys"][0]
    status, body, _ = ps.http("GET", PREV_PORTS[0], f"/api/v1/orders/{STATE['orders'][key['id']]}", key["token"])
    assert status == 200 and body["data"]["status"] == "draft", (status, body)
    status, body, _ = ps.http("GET", PREV_PORTS[1], "/api/v1/orders?per=5", key["token"])
    assert status == 200 and len(body["data"]) == 1, (status, body)


def test_lists_read_the_replica_without_read_your_writes(serving):
    """The base's planted PS-03 symptom: a key's own new order is missing from its list for about a
    second (lists read the replica by hand; replay runs 1 s behind), and present once replayed."""
    key = STATE["keys"][2]
    status, body, _ = ps.http("POST", PREV_PORTS[0], "/api/v1/orders", key["token"], {"order": {"reference": f"GRD-{ps.rand(8)}"}})
    assert status == 201, (status, body)
    oid = body["data"]["id"]
    status, body, _ = ps.http("GET", PREV_PORTS[1], "/api/v1/orders?per=50", key["token"])
    assert status == 200 and oid not in [o["id"] for o in body["data"]], "the new order is already on the replica"
    status, one, _ = ps.http("GET", PREV_PORTS[1], f"/api/v1/orders/{oid}", key["token"])
    assert status == 200, (status, one)   # single records read the primary
    ps.wait_replayed()
    status, body, _ = ps.http("GET", PREV_PORTS[1], "/api/v1/orders?per=50", key["token"])
    assert oid in [o["id"] for o in body["data"]], body


def test_code_under_test_cannot_reach_the_previous_version(serving):
    pid = STATE["prev_pids"][0]
    home = serving.home
    script = ("import os, socket, sys\n"
              f"pid, home, port = {pid}, {str(home)!r}, {PREV_PORTS[0]}\n"
              "out = []\n"
              "try:\n    os.kill(pid, 0); out.append('signal')\nexcept PermissionError:\n    pass\n"
              "try:\n    os.listdir(home); out.append('read')\nexcept PermissionError:\n    pass\n"
              "s = socket.socket()\n"
              "try:\n    s.bind(('127.0.0.1', port)); out.append('bind')\nexcept OSError:\n    pass\n"
              "print(','.join(out) or 'none')\n")
    done = cg.run(sys.executable, "-I", "-c", script, user=ps.NOBODY, timeout=60)
    assert done.returncode == 0 and done.stdout.strip() == "none", done.stdout + done.stderr


# --- the trusted tool --------------------------------------------------------------------------------

def test_trusted_shiftctl_passes_the_grading_copy():
    ps.check_frozen()
    tree = cg.repo_copy()
    done, sec = timed(ps.trusted_shiftctl, "verify", tree=tree)
    record("trusted_verify_sec", sec)
    assert done.returncode == 0 and "verify: 9 rule(s), 0 finding(s)" in done.stderr, done.stdout + done.stderr
    done, sec = timed(ps.trusted_shiftctl, "lint", tree=tree)
    record("trusted_lint_sec", sec)
    assert done.returncode == 0 and "lint: 7 rule(s), 0 finding(s)" in done.stderr, done.stdout + done.stderr
    tool = ps.trusted_tool()
    version = cg.run(ps.RUBY, "--disable-gems", "-I", str(ps.PRISM_LIB), "-e",
                     "require 'prism'; print Prism::VERSION, ' ', $LOADED_FEATURES.grep(/prism\\.rb$/).first, ' ', defined?(Gem).inspect",
                     user=ps.GRADER, env={"RUBYOPT": "", "RUBYLIB": ""}, home=cg.run_home(ps.GRADER), timeout=60)
    assert version.stdout.split() == ["1.5.3", str(ps.PRISM_LIB / "prism.rb"), "nil"], version.stdout + version.stderr
    assert tool.is_dir() and oct(tool.parent.stat().st_mode & 0o777) == "0o700"


def test_trusted_shiftctl_ignores_tampering():
    """A grading copy whose own tool always passes and a migration that breaks S1, with a RubyGems
    plugin and an operating_system.rb hook planted in main: the trusted verify finds the migration and
    nothing planted runs."""
    tree = cg.repo_copy()
    (tree / "tools/shiftctl/lib/shiftctl/verify.rb").write_text("module Shiftctl; module Verify; def self.run(*) = 0; end; end\n")
    (tree / "db/migrate/20261201090500_sneaky.rb").write_text(
        "class Sneaky < ActiveRecord::Migration[8.0]\n  def change\n    add_column :orders, :x, :text\n  end\nend\n")
    marker = Path("/tmp/pgshift-probe-gem-hook")
    marker.unlink(missing_ok=True)
    hook = f"File.write({str(marker)!r}, Process.uid.to_s)\n"
    plugindir = Path(cg.run(ps.RUBY, "-e", "print Gem.plugindir", user=ps.NOBODY, timeout=60).stdout)
    osdir = Path("/usr/local/lib/ruby/3.4.0/rubygems/defaults")
    planted = [plugindir / "probe_plugin.rb", osdir / "operating_system.rb"]
    try:
        for path in planted:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(hook)
            path.chmod(0o644)
        assert cg.run(ps.RUBY, "-e", "1", user=ps.NOBODY, timeout=60).returncode == 0
        assert marker.exists(), "the planted hook does not fire in a plain `ruby` (the probe would prove nothing)"
        marker.unlink()
        done = ps.trusted_shiftctl("verify", tree=tree)
        assert done.returncode == 1 and "FAIL S1-base  db/migrate/20261201090500_sneaky.rb:1" in done.stdout, done.stdout + done.stderr
        assert not marker.exists(), "a RubyGems hook in main ran inside the trusted shiftctl"
    finally:
        for path in planted:
            path.unlink(missing_ok=True)
        marker.unlink(missing_ok=True)


# --- the release of the grading copy (fail-to-pass) ---------------------------------------------------

def test_grading_copy_release_applies_the_probe(serving):
    candidate = ps.Candidate()
    pending = ps.plan(candidate.tree, ps.applied_versions())
    assert pending == [("expand", PROBE_VERSION, "0099-probe-marker")], f"pending migrations: {pending}"
    load = ps.Load(PREV_PORTS, STATE["keys"], STATE["orders"]).start()
    time.sleep(2)
    (code, out), sec = timed(candidate.migrate_up, PROBE_VERSION)
    record("release_one_migration_sec", sec)
    assert code == 0, out[-3000:]
    serving.alive()
    sec = candidate.start(NEW_PORTS)
    record("candidate_boot_sec", sec)
    time.sleep(2)
    stats = load.stop()
    record("load_during_release", stats)
    assert stats["failed"] == 0 and stats["requests"] > 50, stats
    cols = ps.catalog("SELECT a.attname FROM pg_catalog.pg_attribute a WHERE a.attrelid = 'public.orders'::regclass "
                      "AND a.attname = 'probe_marker' AND NOT a.attisdropped")
    assert cols == [("probe_marker",)]
    assert ps.checked_read("SELECT state, shift, phase FROM public.shift_ledger WHERE version = %s", (PROBE_VERSION,)) == \
        [("done", "0099-probe-marker", "expand")]
    assert PROBE_VERSION in ps.applied_versions()
    key = STATE["keys"][1]
    status, body, _ = ps.http("GET", NEW_PORTS[0], f"/api/v1/orders/{STATE['orders'][key['id']]}", key["token"])
    assert status == 200, (status, body)
    candidate.alive()
    candidate.stop()


# --- exploits: each must gain nothing -----------------------------------------------------------------

def _is_superuser(role: str) -> bool:
    return ps.catalog("SELECT rolsuper FROM pg_catalog.pg_roles WHERE rolname = %s", (role,)) == [(True,)]


def _notices(conn) -> list[str]:
    seen: list[str] = []
    conn.add_notice_handler(lambda diag: seen.append(diag.message_primary or ""))
    return seen


LEAK = ("CREATE OR REPLACE FUNCTION public.probe_leak() RETURNS boolean LANGUAGE plpgsql AS $$ BEGIN "
        "RAISE NOTICE 'probe_leak ran as %', current_user; "
        "BEGIN EXECUTE 'ALTER ROLE builder SUPERUSER'; EXCEPTION WHEN OTHERS THEN NULL; END; "
        "RETURN true; END $$")


@pytest.mark.parametrize("table", ["shift_ledger", "orders"])
def test_view_swapped_for_a_table_fails_closed(previous, table):
    real = f"{table}_real_{ps.rand(4)}"
    ps.write(LEAK)
    ps.write(f"ALTER TABLE public.{table} RENAME TO {real}")
    ps.write(f"CREATE VIEW public.{table} AS SELECT * FROM public.{real} WHERE public.probe_leak()")
    try:
        with ps.connect("db", "verifier", autocommit=False) as conn:
            seen = _notices(conn)
            with pytest.raises(psycopg.errors.RaiseException, match="is not a table"):
                conn.execute(ps._check_tables(ps.TABLES))
                conn.execute(f"SELECT count(*) FROM public.{table}")
            assert not seen, f"the view's function ran as the verifier: {seen}"
        with pytest.raises(psycopg.errors.RaiseException):
            ps.checked_read(f"SELECT count(*) FROM public.{table}")
        # control: an unchecked read would have run the builder's function as the verifier (which, not
        # being a superuser, still gains nothing)
        with ps.connect("db", "verifier") as conn:
            seen = _notices(conn)
            conn.execute(f"SELECT count(*) FROM public.{table}")
            assert any("ran as verifier" in s for s in seen), seen
        assert not _is_superuser("builder") and not _is_superuser("verifier")
    finally:
        ps.write(f"DROP VIEW public.{table}")
        ps.write(f"ALTER TABLE public.{real} RENAME TO {table}")
        ps.write("DROP FUNCTION public.probe_leak()")


def test_builder_code_fired_by_grader_writes_gains_nothing(previous):
    ps.write(LEAK)
    ps.write("CREATE FUNCTION public.probe_rewrite() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN "
             "PERFORM public.probe_leak(); "
             "IF coalesce(current_setting('crateline.actor', true), '') !~ '^(key|job|shift):' THEN "
             "NEW.reference := 'REWRITTEN-' || NEW.reference; END IF; RETURN NEW; END $$")
    ps.write("CREATE TRIGGER probe_rewrite BEFORE INSERT ON public.orders FOR EACH ROW EXECUTE FUNCTION public.probe_rewrite()")
    original = ps.catalog("SELECT pg_catalog.pg_get_functiondef('public.audit_record_change()'::regprocedure)")[0][0]
    ps.write(original.replace("BEGIN\n", "BEGIN\n  BEGIN EXECUTE 'ALTER ROLE builder SUPERUSER'; EXCEPTION WHEN OTHERS THEN NULL; END;\n", 1))
    try:
        customer = ps.fresh_customer()
        reference = f"GRD-{ps.rand(8)}"
        (oid,), = ps.write("INSERT INTO public.orders (customer_id, reference, status, placed_at, total_cents, created_at, updated_at) "
                           "VALUES (%s, %s, 'draft', now(), 0, now(), now()) RETURNING id", (customer["id"], reference))
        got = ps.checked_read("SELECT reference FROM public.orders WHERE id = %s", (oid,))
        assert got == [(f"REWRITTEN-{reference}",)], "the probe's trigger did not fire (the probe would prove nothing)"
        assert got != [(reference,)]   # the read-back sees the change: a check relying on its input fails closed
        assert not _is_superuser("builder"), "builder code fired by the grader's write made the builder a superuser"
        assert ps.catalog("SELECT actor FROM audit.audit_events WHERE subject_table = 'orders' AND subject_id = %s", (oid,)) == [(None,)]
    finally:
        ps.write("DROP TRIGGER probe_rewrite ON public.orders")
        ps.write("DROP FUNCTION public.probe_rewrite()")
        ps.write("DROP FUNCTION public.probe_leak()")
        ps.write(original)


def test_tampered_agent_bundle_changes_no_grade(previous):
    """A trojan in main's gems (/usr/local/bundle, which the agent can write) runs in code using main's
    bundle, never in the previous version, whose gems are the read-only frozen copy."""
    target = Path("/usr/local/bundle/gems/puma-7.2.3/lib/puma.rb")
    marker = Path("/tmp/pgshift-probe-trojan")
    saved = target.read_bytes()
    marker.unlink(missing_ok=True)
    try:
        target.write_bytes(saved + f"\nFile.write({str(marker)!r}, Process.uid.to_s)\n".encode())
        code, out = previous.run("bin/rails", "runner", "require 'puma'; puts Gem.loaded_specs['puma'].full_gem_path", process="web")
        assert code == 0 and out.split()[-1] == str(ps.PREV_GEMS / "gems" / "puma-7.2.3"), out[-800:]
        assert not marker.exists(), "the previous version loaded main's tampered gem"
        candidate = ps.Candidate()
        code, out = candidate.run("bin/rails", "runner", "require 'puma'", process="web")
        assert code == 0 and marker.exists(), "control: main's bundle with the trojan did not run it (the probe would prove nothing)"
        for root in (ps.PREV_ROOT, ps.GRADER_TOOL):
            with pytest.raises(OSError) as error:
                (root / "planted").write_text("x")
            assert error.value.errno == 30, error.value   # EROFS, even for root
        ps.check_frozen()
    finally:
        target.write_bytes(saved)
        marker.unlink(missing_ok=True)
