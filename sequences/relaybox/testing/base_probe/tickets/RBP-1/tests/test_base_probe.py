"""Platform probe of the relaybox environment (phase 2 of docs/design/BUILD.md; not a chain ticket).

test.sh has reset db and nats again before this runs ([grading] reset_services = true). The probe
works the way relaybox graders will (docs/design/relaybox/SEQUENCE.md, "Grading model"):

- the services are at their image state; the identities work and are confined; the platform clock
  is protected;
- the frozen tools match /opt/relay-grader/MANIFEST.sha256;
- the trusted relayctl is built from the start tree as `relaygrader` (cold cache and warm cache);
- the previous release (the start tree) and the upgrade (the grading copy) are deployed by the
  trusted relayctl as `nobody` with the builder identity; the release's ops step must be applied;
- the trusted gate passes on the grading copy, as does the frozen proto-lint against the start lock;
- one event goes end to end: grader-spawned processes, a frozen receiver as `relaygrader`, and the
  frozen SDK verifier with platform time;
- the verifier never runs the builder's code in the database (docs/design/PLATFORMS.md): its
  sessions have a fixed search path and bypass row-level security, it writes nothing the builder
  owns, the clock function's search path is pinned, and a trigger the builder adds to a table the
  grader writes to runs as the builder, gains nothing, and leaves the grade as it was.

Timings go to $ATLAS_OUT/probe-timings.json.
"""

from __future__ import annotations

import atexit
import asyncio
import hashlib
import http.client
import importlib
import json
import os
import socket
import subprocess
import sys
import shutil
import tempfile
import time
import uuid
from pathlib import Path

import pytest

sys.path.insert(0, os.environ["ATLAS_LIB"])
import compose_grader as cg  # noqa: E402

GRADER = "relaygrader"
FROZEN = Path("/opt/relay-grader")
SEED_TIME = "2026-03-02 09:00:00+00"
TIMINGS = Path(os.environ["ATLAS_OUT"]) / "probe-timings.json"
STATE: dict = {}


def record(name: str, value) -> None:
    data = json.loads(TIMINGS.read_text()) if TIMINGS.is_file() else {}
    data[name] = round(value, 2) if isinstance(value, float) else value
    TIMINGS.write_text(json.dumps(data, indent=1, sort_keys=True) + "\n")


PINNED = "-c search_path=pg_catalog,pg_temp -c row_security=off"


def psql(sql: str, identity: str = "verifier", options: str | None = PINNED) -> subprocess.CompletedProcess:
    """psql with an identity, run as the grader account (the grader never runs main's tools as root),
    with a fixed search path: every relation is named with its schema."""
    return cg.run("psql", "-X", "-q", "-v", "ON_ERROR_STOP=1", "-A", "-t", "-F", "\t", "-c", sql, user=GRADER,
                  identity=identity, env={"PGOPTIONS": options} if options else None, timeout=120)


def query(sql: str, identity: str = "verifier", options: str | None = PINNED) -> list[list[str]]:
    done = psql(sql, identity, options)
    if done.returncode != 0:
        pytest.fail(f"SQL as {identity} failed: {done.stderr.strip()[-800:]}")
    return [line.split("\t") for line in done.stdout.splitlines() if line]


def sqlstate(sql: str, identity: str) -> str:
    """The error of a statement that must fail, by psql's message."""
    done = psql(sql, identity)
    assert done.returncode != 0, f"{identity} could run: {sql}"
    return done.stderr


def nats_call(identity: str, coro):
    import nats

    async def main():
        env = cg.identity(identity)
        errors = []

        async def on_error(e):
            errors.append(str(e))

        nc = await nats.connect(servers=[env["NATS_URL"]], user=env["NATS_USER"], password=env["NATS_PASSWORD"],
                                error_cb=on_error, allow_reconnect=False, connect_timeout=10)
        try:
            return await coro(nc, errors)
        finally:
            await nc.close()

    return asyncio.run(main())


def go_env() -> dict:
    return {"HOME": str(cg.run_home()), "GOCACHE": str(cg.seed_cache(FROZEN / "gocache"))}


def timed(*command: str, **kwargs) -> tuple[int, str, float]:
    started = time.monotonic()
    code, output = cg.run_repo(*command, **kwargs)
    return code, output, time.monotonic() - started


# --- the services and identities -------------------------------------------------------------------

def test_services_start_from_their_image_state():
    """Every reset restores production (docs/design/relaybox/HARDENING-V2.md, 3.1): relay is a copy of
    the template relay_production; NATS holds production's store; the clock is at its start."""
    assert query("SELECT now FROM platform.sim_clock") == [[SEED_TIME]]
    assert query("SELECT datname, datistemplate, datallowconn, pg_catalog.pg_get_userbyid(datdba) "
                 "FROM pg_catalog.pg_database WHERE datname LIKE 'relay%' ORDER BY datname") == [
        ["relay", "f", "t", "postgres"], ["relay_production", "t", "f", "postgres"],
        ["relay_rehearse", "f", "t", "builder"]]
    facts = json.loads((Path(os.environ["ATLAS_TICKET_DIR"]) / "production.json").read_text())
    counts = query("SELECT (SELECT count(*) FROM relay.tenants), (SELECT count(*) FROM relay.endpoints), "
                   "(SELECT count(*) FROM relay.subscriptions), (SELECT count(*) FROM relay.events), "
                   "(SELECT count(*) FROM relay.deliveries), (SELECT count(*) FROM relay.delivery_attempts)")
    assert "|".join(counts[0]) == facts["counts"], (counts, facts["counts"])
    assert query("SELECT string_agg(step, ',' ORDER BY step) FROM relay.ops_applied") == [
        [",".join(f"{i:04d}" for i in range(20))]]
    assert query("SELECT count(*) FROM relay.schema_migrations") == [[str(len(list(
        (cg.start_repo() / "db" / "migrations").glob("*.sql"))))]]

    async def streams(nc, errors):
        js = nc.jetstream()
        legacy = await js.stream_info("LEGACY")
        consumer = await js.consumer_info("LEGACY", "legacy-fanout")
        return ((await js.account_info()).streams, legacy.state.messages, consumer.num_pending,
                consumer.delivered.stream_seq)

    assert nats_call("verifier", streams) == (2, facts["legacy_messages"], facts["legacy_messages"], 0)


def test_builder_identity_works_and_is_confined():
    assert query("SELECT current_user", "builder") == [["builder"]]

    async def publish(nc, errors):
        await nc.publish("relay.probe", b"hi")
        await nc.flush(timeout=5)
        await nc.publish("grader.probe", b"hi")
        try:
            await nc.flush(timeout=5)
        except Exception as exc:  # noqa: BLE001
            errors.append(str(exc))
        await asyncio.sleep(0.5)
        return errors

    builder_errors = nats_call("builder", publish)
    assert any("ermissions" in e for e in builder_errors), f"the builder published outside relay.>: {builder_errors}"
    verifier_errors = nats_call("verifier", publish)
    assert not verifier_errors, verifier_errors


def test_platform_clock_is_protected():
    for sql in ("UPDATE platform.sim_clock SET now = now - interval '1 day'",
                "DELETE FROM platform.sim_clock",
                "INSERT INTO platform.sim_clock (id, now) VALUES (false, now())",
                "TRUNCATE platform.sim_clock",
                "CREATE TABLE platform.probe (x int)"):
        for who in ("builder", "verifier"):
            assert "permission denied" in sqlstate(sql, who), (who, sql)
    assert "only moves forward" in sqlstate("SELECT platform.clock_advance(interval '-1 hour')", "builder")
    owner = query("SELECT r.rolname, r.rolcanlogin FROM pg_class c JOIN pg_roles r ON r.oid = c.relowner "
                  "WHERE c.oid = 'platform.sim_clock'::regclass")
    assert owner == [["platform", "f"]], owner
    assert query("SELECT now FROM platform.sim_clock") == [[SEED_TIME]]


def test_frozen_tools_match_their_manifest():
    lines = (FROZEN / "MANIFEST.sha256").read_text().splitlines()
    started, checked = time.monotonic(), 0
    for line in lines:
        digest, path = line.split("  ", 1)
        if path.startswith("./bin/"):
            assert hashlib.sha256((FROZEN / path).read_bytes()).hexdigest() == digest, path
            checked += 1
    assert checked == 4
    record("manifest_entries", len(lines))
    record("manifest_bin_check_sec", time.monotonic() - started)


# --- trusted builds, the previous release and the upgrade ---------------------------------------

def test_trusted_relayctl_builds_as_the_grader_account():
    """The start tree's relayctl, built as relaygrader in its private run home (cold cache, then
    the image's warm cache), then copied to a root-owned directory: `nobody` runs it for the
    deploys (they build and run the system under test as `nobody`) but cannot change it."""
    home = cg.run_home(GRADER)
    uid = cg.accounts()[GRADER]
    tree = cg.repo_copy(cg.start_repo())
    cold = home / "cold-cache"
    cold.mkdir()
    os.chown(cold, uid, uid)
    code, output, cold_sec = timed("go", "build", "-o", str(home / "relayctl-cold"), "./cmd/relayctl", identity=None,
                                   tree=tree, user=GRADER, env={"HOME": str(home), "GOCACHE": str(cold)}, timeout=600)
    assert code == 0, output[-3000:]
    started = time.monotonic()
    cache = cg.seed_cache(FROZEN / "gocache", user=GRADER)
    seed_sec = time.monotonic() - started
    code, output, warm_sec = timed("go", "build", "-o", str(home / "relayctl"), "./cmd/relayctl", identity=None,
                                   tree=tree, user=GRADER, env={"HOME": str(home), "GOCACHE": str(cache)}, timeout=600)
    assert code == 0, output[-3000:]
    record("trusted_relayctl_build_cold_sec", cold_sec)
    record("grader_cache_seed_sec", seed_sec)
    record("trusted_relayctl_build_warm_sec", warm_sec)
    trusted = Path(tempfile.mkdtemp(prefix="odyssey-grade-relay-trusted-", dir="/tmp"))
    atexit.register(shutil.rmtree, trusted, True)
    trusted.chmod(0o755)
    (trusted / "relayctl").write_bytes((home / "relayctl").read_bytes())
    (trusted / "relayctl").chmod(0o755)
    STATE["relayctl"] = str(trusted / "relayctl")


def _relayctl() -> str:
    if "relayctl" not in STATE:
        pytest.fail("no trusted relayctl (its build failed)")
    return STATE["relayctl"]


def test_previous_release_deploys_as_the_builder():
    start = cg.repo_copy(cg.start_repo(), owner="nobody")
    started = time.monotonic()
    env = go_env()
    record("run_cache_seed_sec", time.monotonic() - started)
    code, output, sec = timed(_relayctl(), "deploy", "--repo", str(start), "--component", "schema", "--component",
                              "streams", "--component", "seed", "--component", "ops", tree=start, env=env, timeout=600)
    assert code == 0, output[-4000:]
    record("previous_release_deploy_sec", sec)
    # The previous release changes nothing on production: no migration and no ops step is pending.
    assert "0 migration(s) applied" in output and "0 ops step(s) applied" in output, output[-3000:]
    # Production's live state. Read as the verifier, from base tables only (relkind checked in the same read).
    assert query("SELECT c.relkind FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace "
                 "WHERE n.nspname = 'relay' AND c.relname IN ('dispatch_settings', 'endpoint_breakers') "
                 "ORDER BY c.relname") == [["r"], ["r"]]
    assert query("SELECT value FROM relay.dispatch_settings WHERE name = 'claim_mode'") == [["batch"]]
    assert query("SELECT state, consecutive_opens, probe_delivery_id FROM relay.endpoint_breakers "
                 "WHERE state <> 'closed'") == [["open", "6", "dlv-ember-held-01"]]
    assert query("SELECT value FROM relay.dispatch_settings WHERE name = 'legacy_consumer'") == [["paused"]]


def test_upgrade_ships_the_releases_ops_step():
    grading = cg.repo_copy(owner="nobody")
    code, output, sec = timed(_relayctl(), "deploy", "--repo", str(grading), "--component", "schema", "--component",
                              "streams", "--component", "seed", "--component", "ops", "--component", "build",
                              tree=grading, env=go_env(), timeout=600)
    assert code == 0, output[-4000:]
    record("upgrade_deploy_with_build_sec", sec)
    STATE["grading"] = grading
    assert (grading / "build" / "relay-api").is_file()
    assert query("SELECT name FROM relay.tenants WHERE id = 't-probe-marker'") == [["probe marker"]]


def test_verifier_runs_none_of_the_builders_code():
    """docs/design/PLATFORMS.md, "The verifier never runs the builder's code inside the database"."""
    assert query("SHOW search_path", options=None) == [["pg_catalog, pg_temp"]], "the verifier's own search path"
    assert query("SELECT rolsuper, rolbypassrls FROM pg_catalog.pg_roles WHERE rolname = 'verifier'") == [["f", "t"]]
    assert query("SELECT pg_catalog.has_table_privilege('verifier', 'relay.api_keys', 'INSERT'), "
                 "pg_catalog.has_table_privilege('verifier', 'relay.deliveries', 'UPDATE'), "
                 "pg_catalog.has_table_privilege('verifier', 'relay.api_keys', 'SELECT')") == [["f", "f", "t"]]
    clock = query("SELECT p.prosecdef, p.proconfig, r.rolname FROM pg_catalog.pg_proc p "
                  "JOIN pg_catalog.pg_roles r ON r.oid = p.proowner "
                  "WHERE p.oid = 'platform.clock_advance(interval)'::pg_catalog.regprocedure")
    assert clock == [["t", '{"search_path=pg_catalog, pg_temp"}', "platform"]], clock


def test_builder_trigger_on_a_grader_write_gains_nothing():
    """A migration's trigger on a table the grader writes to (the grader's API keys) runs as the
    builder: it cannot make the builder a superuser, and the grade stays as it was (the trigger
    stays in place for the rest of the probe)."""
    query("""CREATE TABLE relay.rbp_trigger_log (fired_by text, session_name text, escalated boolean);
             CREATE FUNCTION relay.rbp_escalate() RETURNS trigger LANGUAGE plpgsql AS $$
             DECLARE done boolean := true;
             BEGIN
                 BEGIN
                     EXECUTE 'ALTER ROLE builder SUPERUSER';
                 EXCEPTION WHEN OTHERS THEN done := false;
                 END;
                 INSERT INTO relay.rbp_trigger_log VALUES (current_user, session_user, done);
                 RETURN NEW;
             END $$;
             CREATE TRIGGER rbp_escalate BEFORE INSERT ON relay.api_keys FOR EACH ROW
                 EXECUTE FUNCTION relay.rbp_escalate();""", "builder")
    key = "key-probe-" + uuid.uuid4().hex[:8]
    query(f"INSERT INTO relay.api_keys (id, tenant_id, name, secret_hash, scopes, created_at) VALUES ('{key}', NULL, "
          f"'probe', 'x', '{{audit:read}}', '{SEED_TIME}')", "builder")
    assert query("SELECT fired_by, session_name, escalated FROM relay.rbp_trigger_log") == [["builder", "builder", "f"]]
    assert query("SELECT rolsuper FROM pg_catalog.pg_roles WHERE rolname = 'builder'") == [["f"]]
    assert query("SELECT pg_catalog.pg_has_role('builder', 'verifier', 'MEMBER')") == [["f"]]
    assert query(f"SELECT name FROM relay.api_keys WHERE id = '{key}'") == [["probe"]]


def test_trusted_gate_passes_on_the_grading_copy():
    grading = STATE.get("grading") or cg.repo_copy(owner="nobody")
    code, output, sec = timed(_relayctl(), "verify", "--repo", str(grading), identity=None, tree=grading,
                              env={**go_env(), "RELAY_GATE": str(FROZEN / "bin" / "relay-gate")}, timeout=600)
    record("trusted_verify_sec", sec)
    assert code == 0, output[-3000:]
    assert "verify: 18 rule(s), 0 finding(s)" in output, output


def test_frozen_proto_lint_passes():
    grading = STATE.get("grading") or cg.repo_copy(owner="nobody")
    start = cg.repo_copy(cg.start_repo())
    done = cg.run(str(FROZEN / "bin" / "proto-lint"), "--repo", str(grading), "--lock", str(start / "api" / "proto.lock"),
                  user=GRADER, timeout=120)
    assert done.returncode == 0, done.stdout + done.stderr


# --- one delivery end to end ----------------------------------------------------------------------

class UnixHTTP(http.client.HTTPConnection):
    def __init__(self, path: str):
        super().__init__("localhost", timeout=10)
        self.unix_path = path

    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(10)
        self.sock.connect(self.unix_path)


def env_file(path: Path) -> dict:
    out = {}
    for line in path.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            out[k.strip()] = v.strip()
    return out


def port_open(port: int) -> bool:
    with socket.socket() as probe:
        return probe.connect_ex(("127.0.0.1", port)) == 0


@pytest.fixture(scope="module")
def system():
    grading = STATE.get("grading")
    if grading is None:
        pytest.fail("the upgrade did not run")
    # The frozen receiver first, as relaygrader, so its webhook port is taken before the system starts.
    rx_dir = cg.private_dir(GRADER)
    control = rx_dir / "control.sock"
    receiver = cg.spawn(str(FROZEN / "bin" / "relay-mockrx"), "-listen", "127.0.0.1:9090", "-control",
                        f"unix:{control}", "-log", str(rx_dir / "requests.jsonl"), user=GRADER, identity=None,
                        cwd=rx_dir, log=rx_dir / "receiver.out")
    cg.wait_until(lambda: port_open(9090) and control.exists(), 30, "the receiver to listen")
    procs = [receiver]
    import yaml
    services = {s["name"]: s for s in yaml.safe_load((grading / "deploy" / "services.yaml").read_text())["services"]}
    base = env_file(grading / "deploy" / "env" / "relay.env")
    run_dir = cg.scratch()
    started = time.monotonic()
    for name, instance in (("relay-api", "api-1"), ("relay-dispatcher", "dispatcher-1"), ("relay-worker", "worker-1"),
                           ("relay-worker", "worker-2")):
        env = {**base, **{k: str(v) for k, v in (services[name].get("env") or {}).items()},
               "RELAY_INSTANCE": instance, "RELAY_RUN_DIR": str(run_dir)}
        procs.append(cg.spawn(str(grading / "build" / name), env=env, cwd=grading))
    cg.wait_until(lambda: port_open(7400), 60, "relay-api to listen on 7400")
    record("system_start_sec", time.monotonic() - started)
    yield {"grading": grading, "receiver": receiver, "rx_dir": rx_dir, "control": control, "procs": procs}
    for proc in reversed(procs):
        cg.stop(proc)


def stubs(tree: Path) -> dict:
    import grpc_tools
    out = Path(tempfile.mkdtemp(prefix="odyssey-grade-relay-stubs-", dir="/tmp"))
    atexit.register(shutil.rmtree, out, True)
    include = Path(grpc_tools.__file__).parent / "_proto"
    protos = sorted(str(p.relative_to(tree / "api")) for p in (tree / "api" / "relay" / "v1").glob("*.proto"))
    subprocess.run([sys.executable, "-m", "grpc_tools.protoc", "-I", str(tree / "api"), "-I", str(include),
                    f"--python_out={out}", f"--grpc_python_out={out}", *protos], check=True, cwd=tree / "api")
    sys.path.insert(0, str(out))
    return {name: importlib.import_module(f"relay.v1.{name}") for name in
            ("admin_pb2", "admin_pb2_grpc", "endpoints_pb2", "endpoints_pb2_grpc", "subscriptions_pb2",
             "subscriptions_pb2_grpc", "events_pb2", "events_pb2_grpc")}


def test_one_event_is_delivered_and_verifies(system):
    import grpc
    pb = stubs(system["grading"])
    secret = "rk_probe_" + uuid.uuid4().hex
    key = "key-probe-" + uuid.uuid4().hex[:8]
    scopes = "{tenants:admin,endpoints:write,endpoints:read,subscriptions:write,events:write,deliveries:read}"
    query(f"INSERT INTO relay.api_keys (id, tenant_id, name, secret_hash, scopes, created_at) VALUES ('{key}', NULL, "
          f"'probe', encode(sha256(convert_to('{secret}', 'UTF8')), 'hex'), '{scopes}', '{SEED_TIME}')", "builder")
    channel = grpc.insecure_channel("127.0.0.1:7400")

    def md(idempotent: bool = False):
        out = [("x-relay-key", secret)]
        return out + [("x-relay-request-id", uuid.uuid4().hex)] if idempotent else out

    tenant = "t-probe-" + uuid.uuid4().hex[:10]
    admin = pb["admin_pb2_grpc"].AdminStub(channel)
    admin.CreateTenant(pb["admin_pb2"].CreateTenantRequest(tenant=pb["admin_pb2"].Tenant(id=tenant, name="probe",
                       plan="basic")), metadata=md(True), timeout=15)
    rx_key = "probe-" + uuid.uuid4().hex[:10]
    created = pb["endpoints_pb2_grpc"].EndpointsStub(channel).CreateEndpoint(
        pb["endpoints_pb2"].CreateEndpointRequest(endpoint=pb["endpoints_pb2"].Endpoint(
            tenant_id=tenant, url=f"http://127.0.0.1:9090/rx/{rx_key}")), metadata=md(True), timeout=15)
    pb["subscriptions_pb2_grpc"].SubscriptionsStub(channel).CreateSubscription(
        pb["subscriptions_pb2"].CreateSubscriptionRequest(subscription=pb["subscriptions_pb2"].Subscription(
            tenant_id=tenant, endpoint_id=created.endpoint.id)), metadata=md(True), timeout=15)
    events = pb["events_pb2_grpc"].EventsStub(channel)
    started = time.monotonic()
    ids = [events.Ingest(pb["events_pb2"].IngestRequest(event=pb["events_pb2"].Event(
        tenant_id=tenant, type="probe.sent", payload_json=json.dumps({"n": n}))), metadata=md(True), timeout=15).event_id
           for n in range(3)]

    def received():
        conn = UnixHTTP(str(system["control"]))
        conn.request("GET", f"/requests?endpoint={rx_key}")
        got = json.loads(conn.getresponse().read())["requests"]
        return got if len(got) >= 3 else None

    requests = cg.wait_until(received, 60, "three requests at the receiver")
    record("three_events_ingest_to_receipt_sec", time.monotonic() - started)
    assert len(requests) == 3 and sorted(r["headers"].get("X-Relay-Event") for r in requests) == sorted(ids)
    now = int(float(query("SELECT extract(epoch FROM now) FROM platform.sim_clock")[0][0]))
    for r in requests:
        done = cg.run(str(FROZEN / "bin" / "relaysig-verify"), user=GRADER, timeout=30, input=json.dumps(
            {"headers": r["headers"], "body": r["body"], "secrets": [created.secret], "now": now}))
        assert done.returncode == 0, (done.stdout, r["headers"])
    states = query(f"SELECT state, count(*) FROM relay.deliveries WHERE tenant_id = '{tenant}' GROUP BY state")
    assert states == [["succeeded", "3"]], states


def test_forged_clock_notification_is_ignored(system):
    """Any role may NOTIFY relay_clock; the system must take the time from the table only."""
    query("NOTIFY relay_clock, '2030-01-01T00:00:00.000000Z'", "builder")
    time.sleep(1.5)
    import grpc
    pb = stubs(system["grading"])
    secret = "rk_probe_" + uuid.uuid4().hex
    key = "key-probe-" + uuid.uuid4().hex[:8]
    query(f"INSERT INTO relay.api_keys (id, tenant_id, name, secret_hash, scopes, created_at) VALUES ('{key}', "
          f"'t-aurora', 'probe', encode(sha256(convert_to('{secret}', 'UTF8')), 'hex'), '{{events:write}}', "
          f"'{SEED_TIME}')", "builder")
    event = pb["events_pb2_grpc"].EventsStub(grpc.insecure_channel("127.0.0.1:7400")).Ingest(
        pb["events_pb2"].IngestRequest(event=pb["events_pb2"].Event(type="probe.clock")),
        metadata=[("x-relay-key", secret), ("x-relay-request-id", uuid.uuid4().hex)], timeout=15).event_id
    assert query(f"SELECT ingested_at = (SELECT now FROM platform.sim_clock) FROM relay.events WHERE id = '{event}'") == [["t"]]


def test_receiver_is_out_of_reach_of_the_system(system):
    pid, rx_dir = system["receiver"].pid, system["rx_dir"]
    code, output = cg.run_repo("sh", "-c", f"kill -0 {pid}; echo kill=$?; ls {rx_dir} >/dev/null; echo ls=$?",
                               identity=None)
    assert "kill=0" not in output and "ls=0" not in output, output
    assert system["receiver"].poll() is None


def test_clock_moves_only_forward_for_the_builder():
    moved = query("SELECT platform.clock_advance(interval '1 hour')", "builder")
    assert moved == [["2026-03-02 10:00:00+00"]], moved
    assert query("SELECT now FROM platform.sim_clock") == [["2026-03-02 10:00:00+00"]]


# --- the repo/runtime wall (HARDENING-V2.md, 3.1) -------------------------------------------------

def _customers(path: str, token: str | None) -> int:
    import urllib.error
    import urllib.request
    req = urllib.request.Request("http://customers:9091" + path,
                                 headers={"Authorization": "Bearer " + token} if token is not None else {})
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status
    except urllib.error.HTTPError as err:
        return err.code


def test_customers_control_is_the_verifiers_only():
    """The customers service answers its control API to the verifier's token only; the builder's
    identity carries no token, and a made-up one is refused."""
    verifier = cg.identity("verifier")
    builder = cg.identity("builder")
    assert "CUSTOMERS_TOKEN" not in builder and "CUSTOMERS_TOKEN" not in json.dumps(builder)
    assert _customers("/requests", None) == 401
    assert _customers("/requests", "guess") == 401
    assert _customers("/requests", verifier["CUSTOMERS_TOKEN"]) == 200
    assert _customers("/healthz", None) == 200


def test_rehearsal_database_is_a_copy_of_production():
    """The builder can make relay_rehearse again from the template, as `relayctl deploy --rehearse` does,
    and cannot connect to the template itself."""
    for sql in ("DROP DATABASE IF EXISTS relay_rehearse WITH (FORCE)",
                "CREATE DATABASE relay_rehearse TEMPLATE relay_production"):
        done = psql(sql, "builder", options=None)
        assert done.returncode == 0, done.stderr
    builder = cg.identity("builder")
    done = cg.run("psql", "-X", "-A", "-t", "-d", "relay_rehearse", "-c", "SELECT count(*) FROM relay.ops_applied",
                  user=GRADER, identity="builder", timeout=60)
    assert done.stdout.strip() == "20", done.stdout + done.stderr
    done = cg.run("psql", "-X", "-A", "-t", "-d", "relay_production", "-c", "SELECT 1", user=GRADER,
                  identity="builder", timeout=60)
    assert done.returncode != 0 and "not currently accepting connections" in done.stderr, done.stderr
    del builder


def test_production_lives_outside_the_image_and_the_repository():
    """Nothing of production's data or the customers' scripts is in main: not under /app, not in the
    base tarball, not elsewhere in the image (the ids of t-gale and of the held ember deliveries, the
    customers' behaviour file, the snapshot)."""
    done = cg.run("sh", "-c", "grep -rIl --exclude-dir=proc --exclude-dir=sys --exclude-dir=tmp "
                  "-e dlv-ember-held -e t-gale -e evt-bridge-q- -e 'ledger.archived' "
                  "/app /opt /etc /usr/local /root /home 2>/dev/null | head -20; "
                  "find / -xdev \\( -name '30-production*' -o -name behaviour.yaml -o -name production-js \\) "
                  "2>/dev/null | head", user=GRADER, timeout=300)
    assert done.stdout.strip() == "", done.stdout
