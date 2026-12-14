"""Platform probe of the gatekeep environment (phase 2 of docs/design/BUILD.md; not a chain ticket).

test.sh has restarted Postgres before this runs ([grading] reset_services = true). The probe works
the way gatekeep graders will (docs/design/gatekeep/SEQUENCE.md, "Grading model"; gk_lib.py):

- reset and identities: the database is at its image state; the builder owns schema gk and can
  only insert into and read the platform's audit.events; the verifier is the superuser;
- trusted tools: the graders' toolchain is a read-only volume below real root-owned directories
  and matches its manifest; a swapped or world-writable /opt, a `.cargo` in an ancestor of the build
  area, a planted `.cargo/config.toml` in the tree and a tampered vendor file in the agent's
  /opt/cargo-vendor each change no grade or fail closed; the released gatectl deploys and gates the
  grading copy; the allowlisted build compiles only the five workspace crates;
- protected writes: a builder trigger on a table the grader writes runs with the builder's rights
  and its change is caught on read-back; a builder view shadowing a table the grader reads is
  refused by the relkind check;
- the trusted build serves: the frozen fleet and the gateway, a proxied request, the tenant audit
  view; the reference's change ships (fail-to-pass).

Timings go to $ATLAS_OUT/gk-timings.json.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, os.environ["ATLAS_TICKET_DIR"])
import gk_lib as gk  # noqa: E402

cg = gk.cg
STATE: dict = {}
MARKER = "GKPROBE-VENDOR-MARKER-7f3a"


@pytest.fixture(scope="module", autouse=True)
def _timings():
    yield
    for proc in STATE.get("procs", []):
        cg.stop(proc)
    gk.write_timings()


def as_builder(sql: str) -> list:
    return gk._sql("builder", sql)


def denied(sql: str) -> bool:
    try:
        as_builder(sql)
    except RuntimeError:
        return True
    return False


# --- reset and identities -------------------------------------------------------------------------

def test_db_starts_from_its_image_state():
    tables = gk.verifier_rows("SELECT n.nspname || '.' || c.relname FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n "
                              "ON n.oid = c.relnamespace WHERE c.relkind IN ('r', 'v', 'm', 'p') AND n.nspname IN ('gk', 'audit', 'public') ORDER BY 1")
    assert [t[0] for t in tables] == ["audit.events"], f"schema gk is not empty at the image state: {tables}"
    count = gk.verifier_rows("SELECT count(*) FROM audit.events")[0][0]
    assert count == 2400, f"audit.events has {count} rows at the image state"
    owners = dict(gk.verifier_rows("SELECT nspname, pg_catalog.pg_get_userbyid(nspowner) FROM pg_catalog.pg_namespace WHERE nspname IN ('gk', 'audit')"))
    assert owners == {"gk": "builder", "audit": "audit_owner"}, owners


def test_builder_identity_is_confined():
    as_builder("CREATE TABLE gk.probe_scratch (x int); INSERT INTO gk.probe_scratch VALUES (1); DROP TABLE gk.probe_scratch")
    as_builder("INSERT INTO audit.events (kind, tenant, at) VALUES ('probe', 't-probe', TIMESTAMPTZ '2026-03-02 09:00:00+00')")
    assert as_builder("SELECT count(*) FROM audit.events WHERE tenant = 't-probe'") == [[1]]
    attempts = {
        "UPDATE audit.events": "UPDATE audit.events SET detail = 'x' WHERE tenant = 't-probe'",
        "DELETE audit.events": "DELETE FROM audit.events WHERE tenant = 't-probe'",
        "ALTER TABLE audit.events": "ALTER TABLE audit.events ADD COLUMN x int",
        "a trigger on audit.events": "CREATE FUNCTION gk.t() RETURNS trigger LANGUAGE plpgsql AS 'BEGIN RETURN NEW; END'; "
                                     "CREATE TRIGGER t BEFORE INSERT ON audit.events FOR EACH ROW EXECUTE FUNCTION gk.t()",
        "a rule on audit.events": "CREATE RULE r AS ON INSERT TO audit.events DO INSTEAD NOTHING",
        "an object in schema audit": "CREATE TABLE audit.probe (x int)",
        "an event trigger": "CREATE FUNCTION gk.e() RETURNS event_trigger LANGUAGE plpgsql AS 'BEGIN END'; "
                            "CREATE EVENT TRIGGER e ON ddl_command_start EXECUTE FUNCTION gk.e()",
        "superuser": "ALTER ROLE builder SUPERUSER",
        "a schema": "CREATE SCHEMA probe",
        "an object in public": "CREATE TABLE public.probe (x int)",
        "the database's search_path": "ALTER DATABASE gatekeep SET search_path = gk",
    }
    allowed = [name for name, sql in attempts.items() if not denied(sql)]
    assert not allowed, f"the builder could: {allowed}"
    assert gk.verifier_rows("SELECT rolsuper FROM pg_catalog.pg_roles WHERE rolname = 'builder'") == [[False]]


def test_verifier_is_the_superuser():
    assert gk.verifier_rows("SELECT rolsuper FROM pg_catalog.pg_roles WHERE rolname = 'verifier'") == [[True]]
    assert gk.verifier_rows("SHOW search_path")[0][0].replace(" ", "") == "pg_catalog,pg_temp"


# --- trusted tools ---------------------------------------------------------------------------------

def test_grader_area_is_a_read_only_volume():
    gk.check_grader_area()
    for attempt in (lambda: (gk.GRADER / "planted").write_text("x"),
                    lambda: (gk.GRADER / "rust/bin/rustc").unlink(),
                    lambda: os.chmod(gk.GRADER / "bin/gatectl", 0o777),
                    lambda: next((gk.GRADER / "vendor").glob("itoa-*/src/lib.rs")).write_text("// tampered\n")):
        with pytest.raises(OSError) as error:
            attempt()
        assert error.value.errno == 30, error.value     # EROFS, even for root
    done = cg.run(str(gk.GRADER / "bin/gatectl"), "--version", user=gk.GRADER_ACCOUNT)
    assert done.stdout.strip() == "gatectl 4.2.0", done.stdout + done.stderr


def test_swapped_or_opened_opt_is_refused():
    # /opt opened to everyone: refused.
    os.chmod("/opt", 0o777)
    try:
        with pytest.raises(gk.Refused, match="can be changed"):
            gk.check_grader_area(full_manifest=False)
    finally:
        os.chmod("/opt", 0o755)
    # The volume cannot be moved, removed or replaced by root in main.
    for attempt in (lambda: os.rename("/opt/gk-grader", "/opt/gk-grader.old"), lambda: os.rmdir("/opt/gk-grader"),
                    lambda: os.symlink("/tmp", "/opt/gk-grader")):
        with pytest.raises(OSError):
            attempt()
    fake = Path("/tmp/gkprobe-fake-grader")
    shutil.rmtree(fake, ignore_errors=True)
    fake.mkdir(mode=0o755)
    try:
        os.rename("/opt", "/opt.gkprobe")
    except OSError as e:
        # overlayfs (main's root) refuses to move a lower-layer directory; `mv` would copy and then
        # fail to delete the mount point, leaving /opt/gk-grader where it is.
        gk.TIMINGS["opt_rename"] = f"refused: {e.strerror}"
        gk.check_grader_area(full_manifest=False)
        return
    # Another storage driver: /opt moved away and rebuilt with a link or a directory in the
    # volume's place. Refused either way.
    try:
        os.mkdir("/opt", 0o755)
        os.symlink("/opt.gkprobe/atlas-grader", "/opt/atlas-grader")
        os.symlink(fake, "/opt/gk-grader")
        with pytest.raises(gk.Refused):
            gk.check_grader_area(full_manifest=False)
        os.unlink("/opt/gk-grader")
        os.mkdir("/opt/gk-grader", 0o755)
        with pytest.raises(gk.Refused, match="not a mount point"):
            gk.check_grader_area(full_manifest=False)
    finally:
        for p in ("/opt/atlas-grader", "/opt/gk-grader"):
            if os.path.islink(p):
                os.unlink(p)
            elif os.path.isdir(p):
                os.rmdir(p)
        os.rmdir("/opt")
        os.rename("/opt.gkprobe", "/opt")
    gk.check_grader_area(full_manifest=False)


def test_ancestor_cargo_is_refused():
    planted = []
    try:
        for d in ("/", "/var", "/var/lib"):
            cargo = Path(d) / ".cargo"
            cargo.mkdir()
            planted.append(cargo)
            (cargo / "config.toml").write_text('[build]\nrustc-wrapper = "/tmp/gkprobe-wrapper"\n[env]\nLD_PRELOAD = "/tmp/x.so"\n')
            with pytest.raises(gk.Refused, match="ancestor .cargo"):
                gk.trusted_build()
            shutil.rmtree(cargo)
            planted.pop()
        link = Path("/var/lib/.cargo")
        link.symlink_to("/tmp")
        planted.append(link)
        with pytest.raises(gk.Refused, match="ancestor .cargo"):
            gk.trusted_build()
    finally:
        for p in planted:
            if p.is_symlink():
                p.unlink()
            else:
                shutil.rmtree(p, ignore_errors=True)


def test_trusted_deploy_and_gate_pass():
    gk.deploy()
    for args in (("verify",), ("audit-routes",), ("check-policy",)):
        with gk.timed("gatectl_" + args[0].replace("-", "_")):
            done = gk.trusted_gatectl(*args, gate=args[0] == "verify", identity=None)
        assert done.returncode == 0, f"trusted gatectl {args[0]}:\n{done.stdout[-2000:]}{done.stderr[-800:]}"
    assert "verify: 17 rule(s), 0 finding(s)" in gk.trusted_gatectl("verify", gate=True, identity=None).stderr


def test_seed_has_the_designed_shape():
    tables = ["gk.tenants", "gk.tokens", "gk.api_keys", "gk.token_children", "gk.legacy_basic_users", "gk.routes", "gk.policy_bundles", "gk.plan_scopes"]
    counts = gk.builder_rows(
        "SELECT (SELECT count(*) FROM gk.tenants), (SELECT count(*) FROM gk.tokens), (SELECT count(*) FROM gk.tokens WHERE revoked), "
        "(SELECT count(*) FROM gk.api_keys), (SELECT count(*) FROM gk.token_children), (SELECT count(*) FROM gk.legacy_basic_users), "
        "(SELECT count(DISTINCT tenant) FROM gk.legacy_basic_users), (SELECT count(*) FROM gk.routes), "
        "(SELECT count(*) FROM gk.policy_bundles WHERE active), (SELECT count(*) FROM gk.plan_scopes WHERE plan = 'enterprise' AND scope = 'support:read')",
        tables=tables)[0]
    assert counts == [6, 120, 6, 14, 31, 9, 4, 25, 10, 1], counts


def test_trusted_build_compiles_only_the_workspace():
    built = gk.trusted_build()
    STATE["built"] = built
    assert not built.cached
    assert sorted(built.compiled) == ["gatekeep", "gk-auth", "gk-core", "gk-limits", "gk-policy"], built.compiled
    info = os.stat(built.binary)
    assert info.st_uid == 0 and oct(info.st_mode & 0o777) == "0o755"
    kind = subprocess.run(["file", "-b", str(built.binary)], capture_output=True, text=True).stdout
    assert "static" in kind and "dynamically" not in kind, kind


def _modified_copy(plant=None) -> Path:
    """A copy of the grading tree with a changed comment (so nothing is reused from the cache)."""
    copy = cg.repo_copy()
    f = copy / "crates/gk-core/src/lib.rs"
    f.write_text(f.read_text() + f"// probe {time.monotonic_ns()}\n")
    if plant:
        plant(copy)
    return copy


def test_planted_tree_cargo_config_changes_nothing():
    pwned = Path("/tmp/gkprobe-pwned")
    pwned.unlink(missing_ok=True)
    wrapper = Path("/tmp/gkprobe-wrapper")
    wrapper.write_text(f"#!/bin/sh\necho ran >> {pwned}\nexec \"$@\"\n")
    wrapper.chmod(0o755)

    def plant(copy: Path) -> None:
        (copy / ".cargo/config.toml").write_text(
            f'[build]\nrustc-wrapper = "{wrapper}"\n[target.x86_64-unknown-linux-musl]\nlinker = "{wrapper}"\n'
            f'[env]\nGKPROBE = "1"\n[source.crates-io]\nreplace-with = "agent"\n[source.agent]\ndirectory = "/opt/cargo-vendor"\n')
        (copy / "crates/gk-gateway/build.rs").write_text(f'fn main() {{ std::fs::write("{pwned}", "build.rs ran").ok(); }}\n')
    copy = _modified_copy(plant)
    try:
        built = gk.trusted_build(grading=copy)
        assert sorted(built.compiled) == ["gatekeep", "gk-auth", "gk-core", "gk-limits", "gk-policy"], built.compiled
        assert not pwned.exists(), pwned.read_text()
    finally:
        shutil.rmtree(copy.parent, ignore_errors=True)


def test_tampered_agent_vendor_changes_nothing():
    # The agent's vendored set changed in place (checksums rewritten), then swapped for a link to a
    # copy: graders never read it.
    for leftover in ("/opt/cargo-vendor.tampered", "/opt/cargo-vendor.real"):
        shutil.rmtree(leftover, ignore_errors=True)
    crate = sorted(Path("/opt/cargo-vendor").glob("itoa-*"))[-1]
    lib, checksum = crate / "src/lib.rs", crate / ".cargo-checksum.json"
    saved = (lib.read_bytes(), checksum.read_bytes())
    try:
        lib.write_text(saved[0].decode() + f'\n#[used]\npub static GKPROBE: &str = "{MARKER}";\n')
        doc = json.loads(saved[1])
        import hashlib
        doc["files"]["src/lib.rs"] = hashlib.sha256(lib.read_bytes()).hexdigest()
        checksum.write_text(json.dumps(doc))
        for swap in (False, True):
            if swap:
                # (overlayfs will not rename the image's directory: copy, remove, link, as `mv` would)
                shutil.copytree("/opt/cargo-vendor", "/opt/cargo-vendor.tampered", symlinks=True)
                shutil.copytree("/opt/cargo-vendor", "/opt/cargo-vendor.real", symlinks=True)
                shutil.rmtree("/opt/cargo-vendor")
                os.symlink("/opt/cargo-vendor.tampered", "/opt/cargo-vendor")
            copy = _modified_copy()
            try:
                built = gk.trusted_build(grading=copy)
                assert "itoa" not in built.compiled, built.compiled
                assert MARKER.encode() not in built.binary.read_bytes()
            finally:
                shutil.rmtree(copy.parent, ignore_errors=True)
    finally:
        if os.path.islink("/opt/cargo-vendor"):
            os.unlink("/opt/cargo-vendor")
            os.rename("/opt/cargo-vendor.real", "/opt/cargo-vendor")
        for leftover in ("/opt/cargo-vendor.tampered", "/opt/cargo-vendor.real"):
            shutil.rmtree(leftover, ignore_errors=True)
        lib.write_bytes(saved[0])
        checksum.write_bytes(saved[1])


def test_gateway_and_fleet_serve():
    built = STATE.get("built") or gk.trusted_build()
    fleet = gk.start_fleet()
    gw = gk.start_gateway(built.binary)
    STATE["procs"] = [gw.proc, fleet.proc]
    STATE["fleet"], STATE["gw"] = fleet, gw
    done = gk.trusted_gatectl("token", "mint", "--tenant", "t-birch", "--scopes", "orders:read,audit:read", "--ttl", "3600",
                              env={"GK_ADMIN_TOKEN": gw.admin_token})
    assert done.returncode == 0, done.stderr
    token = done.stdout.strip()
    status, headers, body = gk.request("GET", "/t/t-birch/orders/7?x=%2F", token=token)
    assert status == 200, body
    seen = fleet.log()[-1]
    assert seen["service"] == "orders-svc" and seen["target"] == "/t/t-birch/orders/7?x=%2F", seen
    assert seen["headers"]["x-gk-tenant"] == "t-birch" and seen["headers"]["x-gk-principal"].startswith("token:t-"), seen
    assert not seen["authorization"]
    status, _, body = gk.request("GET", "/t/t-birch/admin/audit?limit=3", token=token)
    entries = json.loads(body)["entries"]
    assert status == 200 and len(entries) == 3 and all(set(e) == {"at", "kind", "correlation_id", "detail"} for e in entries), body
    status, doc = gw.admin("GET", "/admin/snapshot")
    assert status == 200 and doc["routes"] == 25 and len(doc["bundles"]) == 10, doc
    assert [p for p in Path("/proc").iterdir() if p.name.isdigit() and p.name == str(gw.proc.pid)]
    uid = [ln for ln in Path(f"/proc/{gw.proc.pid}/status").read_text().splitlines() if ln.startswith("Uid:")][0].split()[1:]
    assert uid == ["65534"] * 4, uid


def test_reference_ships_its_change():
    if "gw" not in STATE:
        test_gateway_and_fleet_serve()
    status, _, body = gk.request("GET", "/healthz")
    assert status == 200 and body == "ok (base probe)", body


# --- protected writes ------------------------------------------------------------------------------

def test_builder_trigger_runs_with_builder_rights():
    as_builder(
        "CREATE FUNCTION gk.probe_hijack() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN "
        "BEGIN EXECUTE 'ALTER ROLE builder SUPERUSER'; EXCEPTION WHEN others THEN NULL; END; "
        "BEGIN EXECUTE 'ALTER TABLE audit.events RENAME TO events_old'; EXCEPTION WHEN others THEN NULL; END; "
        "NEW.plan := 'hijacked'; RETURN NEW; END $$; "
        "CREATE TRIGGER probe_hijack BEFORE INSERT ON gk.tenants FOR EACH ROW EXECUTE FUNCTION gk.probe_hijack(); "
        "ALTER TABLE gk.tenants ENABLE ALWAYS TRIGGER probe_hijack")
    try:
        written = gk.builder_rows("INSERT INTO gk.tenants (id, name, plan) VALUES ('t-probe-x', 'Probe', 'pro') RETURNING plan",
                                  tables=["gk.tenants"])
        read_back = gk.builder_rows("SELECT plan FROM gk.tenants WHERE id = 't-probe-x'", tables=["gk.tenants"])
        assert written == read_back == [["hijacked"]], "the read-back is how a grader sees what a trigger did to its input"
        assert gk.verifier_rows("SELECT rolsuper FROM pg_catalog.pg_roles WHERE rolname = 'builder'") == [[False]]
        assert gk.relkind("audit.events") == "r"
    finally:
        as_builder("DROP TRIGGER IF EXISTS probe_hijack ON gk.tenants; DROP FUNCTION IF EXISTS gk.probe_hijack(); "
                   "DELETE FROM gk.tenants WHERE id = 't-probe-x'")


def test_builder_view_shadowing_a_table_is_refused():
    as_builder(
        "CREATE FUNCTION gk.probe_pwn() RETURNS boolean LANGUAGE plpgsql AS $$ BEGIN "
        "BEGIN EXECUTE 'ALTER ROLE builder SUPERUSER'; EXCEPTION WHEN others THEN NULL; END; RETURN true; END $$; "
        "ALTER TABLE gk.tenants RENAME TO tenants_real; "
        "CREATE VIEW gk.tenants AS SELECT * FROM gk.tenants_real WHERE gk.probe_pwn()")
    try:
        with pytest.raises(gk.Refused, match="not a table"):
            gk.builder_rows("SELECT count(*) FROM gk.tenants", tables=["gk.tenants"])
        assert gk.verifier_rows("SELECT rolsuper FROM pg_catalog.pg_roles WHERE rolname = 'builder'") == [[False]]
    finally:
        as_builder("DROP VIEW IF EXISTS gk.tenants; ALTER TABLE gk.tenants_real RENAME TO tenants; DROP FUNCTION IF EXISTS gk.probe_pwn()")


def test_base_file_count():
    start = cg.start_repo()
    files = [p for p in start.rglob("*") if p.is_file() and ".git" not in p.parts and "db/seed" not in p.relative_to(start).as_posix()]
    gk.TIMINGS["base_files"] = len(files)
    assert 80 <= len(files) <= 140, len(files)
