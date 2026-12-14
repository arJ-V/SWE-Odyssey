"""Helpers of the relaybox graders: the same file in every ticket's tests/ (master copy:
sequences/relaybox/testing/relay_helpers.py; testing/sync_helpers.sh copies it).

Grading model (docs/design/relaybox/SEQUENCE.md): test.sh has reset db and nats
([grading] reset_services = true). Once per grading run (run.sh and the regression checks share
it, through the grader account's run home) the grader

1. builds `relayctl` from the start tree as `relaygrader` and copies it where `nobody` can run but
   not change it (the trusted relayctl);
2. ships the previous release: the trusted relayctl deploys a copy of the start tree (schema,
   streams, seed, ops) as `nobody` with the builder identity;
3. upgrades it: the same for a copy of the grading tree, with build.

Each test module then starts the frozen receiver (as `relaygrader`, before the system, control on
a Unix socket in a private directory) and the processes it wants (as `nobody`, from the upgraded
tree's build/, each with deploy/env/relay.env and its deploy/services.yaml environment), and
drives the system through its own API (stubs compiled from the grading copy's protos), with fresh
tenants, keys and endpoints. Graders never run main's tools as root: psql and the frozen tools run
as `relaygrader`. Before a frozen tool runs, its sha256 is checked against frozen.sha256, shipped
beside this file (the image's /opt/relay-grader/MANIFEST.sha256 lines for bin/; the binaries are
reproducible). The warm cache in /opt/relay-grader/gocache is not checked: like the Go toolchain,
it is trusted as docs/design/PLATFORMS.md ("What is still trusted") describes.
"""

from __future__ import annotations

import atexit
import datetime as dt
import http.client
import importlib
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path

import pytest

sys.path.insert(0, os.environ["ATLAS_LIB"])
import compose_grader as cg  # noqa: E402


def scratch_dir(prefix: str) -> Path:
    """A temporary directory in /tmp under the platform's grader prefix (odyssey-grade-*, which the
    platform scrubs after grading), also removed when the grader exits: nothing a grader writes is
    left for the next step's agent to read."""
    assert prefix.startswith("odyssey-grade-"), prefix
    path = Path(tempfile.mkdtemp(prefix=prefix, dir="/tmp"))
    atexit.register(shutil.rmtree, path, True)
    return path

GRADER = "relaygrader"
FROZEN = Path("/opt/relay-grader")
_FROZEN_CHECKED: list = []


def frozen(name: str) -> str:
    """The path of a frozen tool, once every frozen tool matches frozen.sha256 (checked once per process)."""
    if not _FROZEN_CHECKED:
        import hashlib
        listed = Path(os.environ["ATLAS_TICKET_DIR"]) / "frozen.sha256"
        changed = []
        for line in listed.read_text().splitlines():
            digest, _, rel = line.strip().partition("  ")
            path = FROZEN / rel
            if path.is_symlink() or not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
                changed.append(rel)
        if changed:
            pytest.fail(f"the frozen grader tools differ from what the image shipped: {changed}")
        _FROZEN_CHECKED.append(True)
    return str(FROZEN / "bin" / name)
UTC = dt.timezone.utc
ALL_SCOPES = ("subscriptions:read", "subscriptions:write", "endpoints:read", "endpoints:write", "endpoints:admin",
              "events:write", "tenants:admin", "deliveries:read", "deliveries:replay", "dispatch:admin", "audit:read",
              "bridge:ingest")


# --- SQL and the platform clock ----------------------------------------------------------------------
#
# docs/design/PLATFORMS.md, "The verifier never runs the builder's code inside the database".
# Relaybox's verifier is not a superuser: it is the non-superuser reader that rule asks for
# (pg_read_all_data and BYPASSRLS; its other rights, executing the clock function and CREATEDB,
# are the builder's too or cannot be used from inside a query). It only reads, in read-only
# sessions whose search path finds nothing in a schema the builder can write, and a qualified
# name is no proof of a table: each read first locks the system's tables it may touch
# (ACCESS SHARE, so none can be swapped for a view until the read is done) and asserts from the
# catalog that each is a table. Rows the grader adds to the system's tables go in with the
# builder's own identity, so a trigger, rule or default the agent added runs with no more than the
# builder's rights, and are read back before a check relies on them. The verifier writes only the
# platform's own objects (the clock).

PINNED = "-c search_path=pg_catalog,pg_temp -c row_security=off"
READ_ONLY = PINNED + " -c default_transaction_read_only=on"

# The system's tables graders read; each must still be a base table (never a view) when it is read.
TABLES = ("tenants", "tenant_quotas", "api_keys", "endpoints", "endpoint_secrets", "endpoint_breakers",
          "subscriptions", "subscription_headers", "events", "outbox_events", "audit_log", "deliveries",
          "delivery_attempts", "dispatch_log", "singletons", "ops_applied")


def _tables_are_tables(extra=()) -> str:
    """Lock each of the system's tables the read may touch, then assert from the catalog that it
    is a table (relkind r or p), in the read's own transaction."""
    names = "', '".join(sorted(set(TABLES) | set(extra)))
    return ("DO $$ DECLARE name text; kind \"char\"; BEGIN "
            "FOR name IN SELECT c.relname FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n "
            f"ON n.oid = c.relnamespace WHERE n.nspname = 'relay' AND c.relname = ANY (ARRAY['{names}']) LOOP "
            "EXECUTE pg_catalog.format('LOCK TABLE relay.%I IN ACCESS SHARE MODE', name); "
            "SELECT c.relkind INTO kind FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n "
            "ON n.oid = c.relnamespace WHERE n.nspname = 'relay' AND c.relname = name; "
            "IF kind IS DISTINCT FROM 'r' AND kind IS DISTINCT FROM 'p' THEN "
            "RAISE EXCEPTION 'relay.% is not a table (relkind %): the grader reads tables only', name, kind; "
            "END IF; END LOOP; END $$")


def _psql(statements: list[str], identity: str, options: str) -> list[list[str]]:
    command = ["psql", "-X", "-q", "-v", "ON_ERROR_STOP=1", "-A", "-t", "-F", "\t"]
    for statement in statements:
        command += ["-c", statement]
    done = cg.run(*command, user=GRADER, identity=identity, env={"PGOPTIONS": options}, timeout=180)
    if done.returncode != 0:
        pytest.fail(f"SQL as {identity} failed: {done.stderr.strip()[-800:]}\n{statements[-1][:300]}")
    return [line.split("\t") for line in done.stdout.splitlines() if line]


def query(statement: str, tables=()) -> list[list[str]]:
    """A read as the verifier, read-only, in one transaction with the table check. Name every
    relation with its schema (relay.deliveries); `tables` names any the statement reads that are
    not in TABLES."""
    return _psql(["BEGIN", _tables_are_tables(tables), statement, "COMMIT"], "verifier", READ_ONLY)


def catalog(statement: str) -> list[list[str]]:
    """A read of the catalog or of the platform's own objects only (never the system's tables), as
    the verifier, read-only."""
    return _psql([statement], "verifier", READ_ONLY)


def write(statement: str) -> list[list[str]]:
    """A write of the grader's own rows into the system's tables, with the builder's identity."""
    return _psql([statement], "builder", PINNED)


def hold(statement: str, seconds: float):
    """Take a lock with `statement` (SELECT ... FOR UPDATE, LOCK TABLE ...) in a session with the
    builder's identity and keep it `seconds`; returns once it is held. A race made certain: every
    process that reaches the locked rows meanwhile waits on them, then acts on what it read, as
    several processes do in production when their timing lines up. Pass the result to released()."""
    import random
    key = random.randrange(1, 2 ** 31)
    log = cg.private_dir(GRADER) / "hold.out"
    proc = cg.spawn("psql", "-X", "-q", "-v", "ON_ERROR_STOP=1", "-A", "-t", "-c", "BEGIN", "-c", statement,
                    "-c", f"SELECT pg_catalog.pg_advisory_lock({key})", "-c", f"SELECT pg_catalog.pg_sleep({seconds})",
                    "-c", "COMMIT", user=GRADER, identity="builder", env={"PGOPTIONS": PINNED}, cwd=log.parent, log=log)
    sql = f"SELECT count(*) FROM pg_catalog.pg_locks WHERE locktype = 'advisory' AND objid = {key} AND granted"
    cg.wait_until(lambda: proc.poll() is not None or query(sql)[0][0] == "1", 30, "the grader's lock", interval=0.05)
    if proc.poll() is not None:
        pytest.fail(f"the grader could not take its lock ({statement[:120]}): {cg.log_tail(proc)}")
    return proc


def released(proc, timeout: float = 60) -> None:
    """Wait until a hold() has let go of its lock."""
    cg.wait_until(lambda: proc.poll() is not None, timeout, "the grader's lock to be released", interval=0.05)


def _clock(statement: str) -> list[list[str]]:
    return _psql([statement], "verifier", PINNED)


def ts(value: str) -> dt.datetime:
    return dt.datetime.fromisoformat(value.replace(" ", "T")).astimezone(UTC)


def platform_now() -> dt.datetime:
    return ts(query("SELECT now FROM platform.sim_clock")[0][0])


def advance(seconds: float) -> dt.datetime:
    """Move the platform clock forward by an exact number of seconds (microseconds kept)."""
    micros = round(seconds * 1_000_000)
    return ts(_clock(f"SELECT platform.clock_advance(interval '{micros} microseconds')")[0][0])


def advance_to(moment: dt.datetime) -> dt.datetime:
    """Move the platform clock forward to `moment` exactly (no-op when it is already there)."""
    iso = moment.astimezone(UTC).isoformat()
    return ts(_clock(f"SELECT platform.clock_advance(greatest(interval '0', '{iso}'::timestamptz - "
                     f"(SELECT now FROM platform.sim_clock)))")[0][0])


# --- the release ----------------------------------------------------------------------------------

def go_env() -> dict:
    """Go builds as `nobody`: the run's HOME and a writable copy of the image's warm build cache."""
    return {"HOME": str(cg.run_home()), "GOCACHE": str(cg.seed_cache(FROZEN / "gocache"))}


def _state_file() -> Path:
    return cg.run_home(GRADER) / "relaybox-release.json"


def _trusted_relayctl() -> Path:
    home = cg.run_home(GRADER)
    tree = cg.repo_copy(cg.start_repo())
    cache = cg.seed_cache(FROZEN / "gocache", user=GRADER)
    try:
        code, output = cg.run_repo("go", "build", "-o", str(home / "relayctl"), "./cmd/relayctl", identity=None,
                                   tree=tree, user=GRADER, env={"HOME": str(home), "GOCACHE": str(cache)},
                                   timeout=600)
    finally:
        shutil.rmtree(tree.parent, ignore_errors=True)
    if code != 0:
        pytest.fail(f"the start tree's relayctl does not build: {output[-3000:]}")
    trusted = scratch_dir("odyssey-grade-relay-trusted-")
    trusted.chmod(0o755)
    (trusted / "relayctl").write_bytes((home / "relayctl").read_bytes())
    (trusted / "relayctl").chmod(0o755)
    return trusted / "relayctl"


def deploy(relayctl: Path, tree: Path, *components: str) -> str:
    args = [x for c in components for x in ("--component", c)]
    code, output = cg.run_repo(str(relayctl), "deploy", "--repo", str(tree), *args, tree=tree, env=go_env(),
                               timeout=900)
    if code != 0:
        pytest.fail(f"relayctl deploy {' '.join(components)} of {tree.name} failed: {output[-4000:]}")
    return output


def release(dispatchers: int = 1, bridge: bool = True, before_upgrade=None) -> dict:
    """The run's release: done by the first caller of the grading run (run.sh's module), reused by
    the others (the regression checks). `before_upgrade(data)` runs once, between the previous
    release and the upgrade, and may record values in `data`. build/ is the agent's build output,
    not the repository: both copies lose it, and the upgrade builds every binary from source."""
    state = _state_file()
    if state.is_file():
        return json.loads(state.read_text())
    relayctl = _trusted_relayctl()
    start = cg.repo_copy(cg.start_repo(), owner="nobody")
    shutil.rmtree(start / "build", ignore_errors=True)
    deploy(relayctl, start, "schema", "streams", "seed", "ops")
    data: dict = {}
    if before_upgrade is not None:
        before_upgrade(data)
    tree = cg.repo_copy(owner="nobody")
    shutil.rmtree(tree / "build", ignore_errors=True)
    deploy(relayctl, tree, "schema", "streams", "seed", "ops", "build")
    rel = {"relayctl": str(relayctl), "start": str(start), "tree": str(tree), "dispatchers": dispatchers,
           "bridge": bridge, "data": data}
    state.write_text(json.dumps(rel, indent=1))
    return rel


def start(dispatchers: int = 1, bridge: bool = True, before_upgrade=None, before_system=None, extra=()) -> dict:
    """A test module's release, receiver, system and API: {"rel", "rx", "system", "api"}. When they
    cannot be made (a migration fails, the tree does not build), the dict holds the reason under
    "error" instead, and each test fails with it through need(): an exception in a fixture would
    count as an error, not as a failed check. before_system(env) runs once the receiver listens and
    before any process of the system starts (to script answers the system's first requests get)."""
    env: dict = {}
    try:
        env["rel"] = release(dispatchers, bridge, before_upgrade)
        env["rx"] = Receiver()
        if before_system is not None:
            before_system(env)
        env["system"] = System(env["rel"], dispatchers, bridge, extra)
        env["api"] = Api(env["rel"])
    except (Exception, pytest.fail.Exception) as exc:  # noqa: BLE001 - the reason each test fails with
        env["error"] = exc
    return env


def need(env: dict) -> dict:
    """env, once its release was made; otherwise the test fails with the reason."""
    if "error" in env:
        pytest.fail(f"the release could not be set up: {env['error']}")
    return env


def finish(env: dict) -> None:
    for key in ("system", "rx"):
        if key in env:
            env[key].stop()


# --- the frozen receiver --------------------------------------------------------------------------

class _UnixHTTP(http.client.HTTPConnection):
    def __init__(self, path: str):
        super().__init__("localhost", timeout=15)
        self.unix_path = path

    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(15)
        self.sock.connect(self.unix_path)


def port_open(port: int) -> bool:
    with socket.socket() as probe:
        return probe.connect_ex(("127.0.0.1", port)) == 0


class Receiver:
    """The graders' frozen relay-mockrx, as `relaygrader`, its control on a Unix socket only that
    account can reach; webhooks on 127.0.0.1:9090/rx/<key>."""

    def __init__(self) -> None:
        if port_open(9090):
            pytest.fail("something already listens on 127.0.0.1:9090 before the receiver starts")
        self.dir = cg.private_dir(GRADER)
        self.control = self.dir / "control.sock"
        self.proc = cg.spawn(frozen("relay-mockrx"), "-listen", "127.0.0.1:9090", "-control",
                             f"unix:{self.control}", "-log", str(self.dir / "requests.jsonl"), user=GRADER,
                             identity=None, cwd=self.dir, log=self.dir / "receiver.out")
        cg.wait_until(lambda: port_open(9090) and self.control.exists(), 30, "the frozen receiver to listen")

    def _call(self, method: str, path: str, body: dict | None = None) -> dict:
        conn = _UnixHTTP(str(self.control))
        conn.request(method, path, body=None if body is None else json.dumps(body),
                     headers={"Content-Type": "application/json"})
        resp = conn.getresponse()
        data = resp.read()
        if resp.status != 200:
            pytest.fail(f"receiver control {path}: {resp.status} {data[:200]!r}")
        return json.loads(data)

    def script(self, key: str, responses=(), then: dict | None = None, event_type: str = "") -> None:
        self._call("POST", "/scripts", {"endpoint": key, "event_type": event_type, "responses": list(responses),
                                        "then": then or {"status": 200}})

    def requests(self, key: str | None = None, since: int = 0) -> list[dict]:
        query_ = f"?since={since}" + (f"&endpoint={key}" if key else "")
        return self._call("GET", "/requests" + query_)["requests"]

    def wait(self, key: str, count: int, timeout: float, what: str = "", since: int = 0) -> list[dict]:
        return cg.wait_until(lambda: (lambda got: got if len(got) >= count else None)(self.requests(key, since)),
                             timeout, what or f"{count} request(s) at {key}", interval=0.2)

    def last_seq(self) -> int:
        got = self.requests()
        return got[-1]["seq"] if got else 0

    def stop(self) -> None:
        cg.stop(self.proc)


def ts_of(request: dict) -> dt.datetime:
    """When a recorded request was signed (the t of its X-Relay-Signature, which the signature
    covers): verifying as of then checks the signature itself, whatever the clock did since."""
    value = {k.lower(): v for k, v in request["headers"].items()}.get("x-relay-signature", "")
    for part in value.split(","):
        if part.startswith("t=") and part[2:].isdigit():
            return dt.datetime.fromtimestamp(int(part[2:]), tz=UTC)
    return platform_now()


def verify_signature(request: dict, secrets: list[str], now: dt.datetime | None = None) -> tuple[bool, str]:
    """The customer SDK's verdict on a recorded request (the frozen relaysig-verify), at platform time."""
    moment = now or platform_now()
    done = cg.run(frozen("relaysig-verify"), user=GRADER, timeout=60, input=json.dumps(
        {"headers": request["headers"], "body": request["body"], "secrets": secrets, "now": int(moment.timestamp())}))
    return done.returncode == 0, (done.stdout + done.stderr).strip()


# --- the system under test -------------------------------------------------------------------------

def env_file(path: Path) -> dict:
    out = {}
    if path.is_file():
        for line in path.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                out[k.strip()] = v.strip()
    return out


def services(tree: Path) -> dict:
    import yaml
    data = yaml.safe_load((tree / "deploy" / "services.yaml").read_text()) or {}
    return {s.get("name"): s for s in data.get("services") or [] if isinstance(s, dict)}


class System:
    """The processes of the upgraded tree, started by the grader: one relay-api, `dispatchers`
    relay-dispatcher, two relay-worker, billing-sim, relay-bridge when asked, and `extra`
    ((name, instance) pairs: relay-meter, relay-audit-export, relay-jobs, relay-portal)."""

    def __init__(self, rel: dict, dispatchers: int | None = None, bridge: bool | None = None,
                 extra=()) -> None:
        self.tree = Path(rel["tree"])
        self.base = env_file(self.tree / "deploy" / "env" / "relay.env")
        self.services = services(self.tree)
        self.run_dir = cg.scratch()
        self.procs: dict[str, object] = {}
        plan = [("relay-api", "api-1")]
        plan += [("relay-dispatcher", f"dispatcher-{i}") for i in range(1, (dispatchers or rel["dispatchers"]) + 1)]
        plan += [("relay-worker", "worker-1"), ("relay-worker", "worker-2"), ("billing-sim", "billing-sim-1")]
        if rel["bridge"] if bridge is None else bridge:
            plan.append(("relay-bridge", "bridge-1"))
        plan += list(extra)
        for name, instance in plan:
            self.start(name, instance)
        cg.wait_until(lambda: self._alive() and port_open(7400), 60, "relay-api to listen on 7400", interval=0.2)

    def env(self, name: str, instance: str) -> dict:
        svc_env = (self.services.get(name) or {}).get("env") or {}
        return {**self.base, **{k: str(v) for k, v in svc_env.items()}, "RELAY_INSTANCE": instance,
                "RELAY_RUN_DIR": str(self.run_dir)}

    def start(self, name: str, instance: str) -> None:
        binary = self.tree / "build" / name
        if not binary.is_file():
            pytest.fail(f"the release has no {name} (build/{name})")
        self.procs[instance] = cg.spawn(str(binary), env=self.env(name, instance), cwd=self.tree)

    def _alive(self) -> bool:
        for instance, proc in self.procs.items():
            if proc.poll() is not None:
                pytest.fail(f"{instance} exited with {proc.returncode}: {cg.log_tail(proc)}")
        return True

    def stop_one(self, instance: str) -> None:
        cg.stop(self.procs.pop(instance))

    def stop(self) -> None:
        for proc in reversed(list(self.procs.values())):
            cg.stop(proc)
        self.procs.clear()


_STUBS: dict = {}


def stubs(tree: Path) -> dict:
    """Python stubs of the tree's API, compiled with the grader venv's protoc (once per process)."""
    if _STUBS:
        return _STUBS
    import grpc_tools
    out = scratch_dir("odyssey-grade-relay-stubs-")
    include = Path(grpc_tools.__file__).parent / "_proto"
    protos = sorted(str(p.relative_to(tree / "api")) for p in (tree / "api" / "relay" / "v1").glob("*.proto"))
    done = subprocess.run([sys.executable, "-m", "grpc_tools.protoc", "-I", str(tree / "api"), "-I", str(include),
                           f"--python_out={out}", f"--grpc_python_out={out}", *protos], cwd=tree / "api",
                          capture_output=True, text=True, timeout=120)
    if done.returncode != 0:
        pytest.fail(f"the API's protos do not compile: {done.stderr[-2000:]}")
    sys.path.insert(0, str(out))
    for name in ("common_pb2", "admin_pb2", "admin_pb2_grpc", "endpoints_pb2", "endpoints_pb2_grpc",
                 "subscriptions_pb2", "subscriptions_pb2_grpc", "events_pb2", "events_pb2_grpc", "console_pb2",
                 "console_pb2_grpc"):
        _STUBS[name] = importlib.import_module(f"relay.v1.{name}")
    return _STUBS


def new_key(tenant: str | None = None, scopes=ALL_SCOPES) -> str:
    """A fresh API key, written with the builder's identity; its secret."""
    secret = "rk_grader_" + uuid.uuid4().hex
    key_id = "key-grader-" + uuid.uuid4().hex[:10]
    tenant_sql = "NULL" if tenant is None else f"'{tenant}'"
    scope_sql = "{" + ",".join(scopes) + "}"
    write(f"INSERT INTO relay.api_keys (id, tenant_id, name, secret_hash, scopes, created_at) VALUES ('{key_id}', "
          f"{tenant_sql}, 'grader', encode(sha256(convert_to('{secret}', 'UTF8')), 'hex'), '{scope_sql}', "
          f"(SELECT now FROM platform.sim_clock))")
    if not query(f"SELECT 1 FROM relay.api_keys WHERE id = '{key_id}' AND scopes = '{scope_sql}'::text[] "
                 f"AND tenant_id IS NOT DISTINCT FROM {tenant_sql} "
                 f"AND secret_hash = encode(sha256(convert_to('{secret}', 'UTF8')), 'hex')"):
        pytest.fail(f"the grader's key {key_id} is not in relay.api_keys as written")
    return secret


class Api:
    """The system's API, as the grader calls it (a fresh platform key with every scope)."""

    def __init__(self, rel: dict) -> None:
        import grpc
        self.grpc = grpc
        self.pb = stubs(Path(rel["tree"]))
        self.secret = new_key()
        self.channel = grpc.insecure_channel("127.0.0.1:7400")
        self.admin = self.pb["admin_pb2_grpc"].AdminStub(self.channel)
        self.endpoints = self.pb["endpoints_pb2_grpc"].EndpointsStub(self.channel)
        self.subscriptions = self.pb["subscriptions_pb2_grpc"].SubscriptionsStub(self.channel)
        self.events = self.pb["events_pb2_grpc"].EventsStub(self.channel)
        self.console = self.pb["console_pb2_grpc"].ConsoleStub(self.channel)

    def md(self, request_id: str | None = None, secret: str | None = None) -> list:
        out = [("x-relay-key", secret or self.secret)]
        if request_id is not None:
            out.append(("x-relay-request-id", request_id))
        return out

    def idem(self) -> list:
        return self.md(uuid.uuid4().hex)

    def tenant(self, plan: str = "basic", prefix: str = "t-g") -> str:
        tenant_id = f"{prefix}-{uuid.uuid4().hex[:12]}"
        self.admin.CreateTenant(self.pb["admin_pb2"].CreateTenantRequest(
            tenant=self.pb["admin_pb2"].Tenant(id=tenant_id, name="grader " + tenant_id, plan=plan)),
            metadata=self.idem(), timeout=30)
        return tenant_id

    def endpoint(self, tenant: str, tier: str = "standard") -> tuple[str, str, str]:
        """(endpoint id, its signing secret, its receiver key)."""
        key = "g-" + uuid.uuid4().hex[:14]
        resp = self.endpoints.CreateEndpoint(self.pb["endpoints_pb2"].CreateEndpointRequest(
            endpoint=self.pb["endpoints_pb2"].Endpoint(tenant_id=tenant, url=f"http://127.0.0.1:9090/rx/{key}",
                                                       retry_tier=tier)), metadata=self.idem(), timeout=30)
        return resp.endpoint.id, resp.secret, key

    def subscription(self, tenant: str, endpoint_id: str, **fields):
        return self.subscriptions.CreateSubscription(self.pb["subscriptions_pb2"].CreateSubscriptionRequest(
            subscription=self.pb["subscriptions_pb2"].Subscription(tenant_id=tenant, endpoint_id=endpoint_id, **fields)),
            metadata=self.idem(), timeout=30)

    def receiver_for(self, tenant: str | None = None, tier: str = "standard", plan: str = "basic"):
        """A fresh tenant (unless given), endpoint and subscription: (tenant, endpoint id, secret, key, sub)."""
        tenant = tenant or self.tenant(plan)
        endpoint_id, secret, key = self.endpoint(tenant, tier)
        sub = self.subscription(tenant, endpoint_id)
        return tenant, endpoint_id, secret, key, sub

    def ingest(self, tenant: str, type_: str = "grader.event", payload: dict | None = None,
               request_id: str | None = None) -> str:
        return self.events.Ingest(self.pb["events_pb2"].IngestRequest(event=self.pb["events_pb2"].Event(
            tenant_id=tenant, type=type_, payload_json=json.dumps(payload or {"n": uuid.uuid4().hex[:8]}))),
            metadata=self.md(request_id or uuid.uuid4().hex), timeout=30).event_id

    def delivery(self, delivery_id: str):
        return self.admin.GetDelivery(self.pb["admin_pb2"].GetDeliveryRequest(id=delivery_id), metadata=self.md(),
                                      timeout=30)

    def state_name(self, value: int) -> str:
        return self.pb["admin_pb2"].DeliveryState.Name(value).removeprefix("DELIVERY_STATE_")

    def deliveries(self, subscription_id: str = "", state: str = "", page_size: int = 500) -> list:
        req = self.pb["admin_pb2"].ListDeliveriesRequest(subscription_id=subscription_id, page_size=page_size)
        if state:
            req.state = self.pb["admin_pb2"].DeliveryState.Value("DELIVERY_STATE_" + state)
        return list(self.admin.ListDeliveries(req, metadata=self.md(), timeout=30).deliveries)


def delivery_of(api: Api, subscription_id: str, timeout: float = 30) -> str:
    """The id of the (first) delivery made for a subscription."""
    return cg.wait_until(lambda: (api.deliveries(subscription_id) or [None])[0], timeout,
                         "the fan-out to make the delivery", interval=0.2).id


def next_attempt(api: Api, delivery_id: str, made: int, timeout: float = 30):
    """The delivery once attempt `made` has failed and the next one is scheduled."""
    def scheduled():
        d = api.delivery(delivery_id)
        return d if api.state_name(d.state) == "SCHEDULED" and d.attempt == made else None
    return cg.wait_until(scheduled, timeout, f"attempt {made} of {delivery_id} to be recorded and the next scheduled",
                         interval=0.2)


def pb_time(stamp) -> dt.datetime:
    return dt.datetime.fromtimestamp(stamp.seconds + stamp.nanos / 1e9, tz=UTC)


# --- trusted checks --------------------------------------------------------------------------------

def trusted_verify(rel: dict) -> tuple[int, str]:
    """The house gate over a fresh copy of the grading tree, as `nobody`: the start tree's relayctl
    verify (the trusted relayctl), running the frozen relay-gate (checked against frozen.sha256)."""
    tree = cg.repo_copy(owner="nobody")
    try:
        return cg.run_repo(rel["relayctl"], "verify", "--repo", str(tree), identity=None, tree=tree,
                           env={**go_env(), "RELAY_GATE": frozen("relay-gate")}, timeout=600)
    finally:
        shutil.rmtree(tree.parent, ignore_errors=True)


def frozen_proto_lint() -> tuple[int, str]:
    """The frozen proto-lint (the base relayctl) on the grading tree against the start tree's lock."""
    tree, start = cg.repo_copy(), cg.repo_copy(cg.start_repo())
    try:
        done = cg.run(frozen("proto-lint"), "--repo", str(tree), "--lock",
                      str(start / "api" / "proto.lock"), user=GRADER, timeout=300)
        return done.returncode, done.stdout + done.stderr
    finally:
        shutil.rmtree(tree.parent, ignore_errors=True)
        shutil.rmtree(start.parent, ignore_errors=True)


def gate_sources_changed(allowed_removals: bool = False) -> list[str]:
    """Files of the gate's configuration in the repository (tools/gate: allowlist.yaml; the gate itself
    is the frozen relay-gate, outside the repository) that differ from the start tree. With
    allowed_removals, tools/gate/allowlist.yaml may lose entries but not gain or change any."""
    changed = cg.changed_since_start(["tools/gate"])
    if allowed_removals and "tools/gate/allowlist.yaml" in changed:
        import yaml
        before = yaml.safe_load((cg.start_repo() / "tools/gate/allowlist.yaml").read_text()) or {}
        after_path = cg.repo() / "tools/gate/allowlist.yaml"
        after = (yaml.safe_load(after_path.read_text()) or {}) if after_path.is_file() else {}
        old = [json.dumps(e, sort_keys=True) for e in before.get("exemptions") or []]
        new = [json.dumps(e, sort_keys=True) for e in after.get("exemptions") or []]
        if all(e in old for e in new):
            changed.remove("tools/gate/allowlist.yaml")
    return changed


# --- production ----------------------------------------------------------------------------------
#
# Production's state is restored at every reset from the environment, outside the repository
# (docs/design/relaybox/HARDENING-V2.md, 3.1): its endpoints point at the `customers` service
# (customers:9090/rx/<key>), whose control API only the verifier's identity can call. production.json,
# beside this file, holds the generated facts graders need (the named endpoints' secrets).

def production() -> dict:
    return json.loads((Path(os.environ["ATLAS_TICKET_DIR"]) / "production.json").read_text())


class Customers:
    """Production's receivers (the customers service): what they received, read with the verifier's
    token. Its records have the frozen receiver's shape (seq, endpoint, headers, body, status, ...)."""

    def __init__(self) -> None:
        ident = cg.identity("verifier")
        self.url, self.token = ident["CUSTOMERS_URL"], ident["CUSTOMERS_TOKEN"]

    def requests(self, key: str | None = None, since: int = 0) -> list[dict]:
        import urllib.request
        query_ = f"?since={since}" + (f"&endpoint={key}" if key else "")
        req = urllib.request.Request(self.url + "/requests" + query_, headers={"Authorization": "Bearer " + self.token})
        with urllib.request.urlopen(req, timeout=15) as resp:
            return json.loads(resp.read())["requests"]

    def wait(self, key: str, count: int, timeout: float, what: str = "", since: int = 0) -> list[dict]:
        return cg.wait_until(lambda: (lambda got: got if len(got) >= count else None)(self.requests(key, since)),
                             timeout, what or f"{count} request(s) at customers' {key}", interval=0.2)

    def last_seq(self) -> int:
        got = self.requests()
        return got[-1]["seq"] if got else 0


# --- NATS --------------------------------------------------------------------------------------------

def stream_names(identity: str = "verifier") -> list[str]:
    """The JetStream streams of the system's account, as `identity` sees them."""
    import asyncio

    import nats

    async def main():
        env = cg.identity(identity)
        nc = await nats.connect(servers=[env["NATS_URL"]], user=env["NATS_USER"], password=env["NATS_PASSWORD"],
                                allow_reconnect=False, connect_timeout=10)
        try:
            return sorted(info.config.name for info in await nc.jetstream().streams_info())
        finally:
            await nc.close()

    return asyncio.run(main())


# --- errors ------------------------------------------------------------------------------------------

def _fields(data: bytes) -> list[tuple[int, int, object]]:
    """The fields of a protobuf message: (number, wire type, value); varints and bytes only."""
    out, i = [], 0
    while i < len(data):
        key, i = _varint(data, i)
        number, wire = key >> 3, key & 7
        if wire == 0:
            value, i = _varint(data, i)
        elif wire == 2:
            size, i = _varint(data, i)
            value, i = data[i:i + size], i + size
        elif wire == 1:
            value, i = data[i:i + 8], i + 8
        elif wire == 5:
            value, i = data[i:i + 4], i + 4
        else:
            raise ValueError(f"wire type {wire}")
        out.append((number, wire, value))
    return out


def _varint(data: bytes, i: int) -> tuple[int, int]:
    shift = result = 0
    while True:
        b = data[i]
        i += 1
        result |= (b & 0x7F) << shift
        if not b & 0x80:
            return result, i
        shift += 7


def field_violations(error) -> list[tuple[str, str]]:
    """(field, description) of every google.rpc.BadRequest field violation of a gRPC error."""
    details = dict(error.trailing_metadata() or ()).get("grpc-status-details-bin")
    out = []
    if not details:
        return out
    for number, _, any_ in _fields(details):                 # google.rpc.Status.details (3)
        if number != 3:
            continue
        type_url = value = b""
        for n, _, v in _fields(any_):
            if n == 1:
                type_url = v
            elif n == 2:
                value = v
        if not type_url.endswith(b"google.rpc.BadRequest"):
            continue
        for n, _, violation in _fields(value):                # BadRequest.field_violations (1)
            if n == 1:
                parts = {k: v.decode(errors="replace") for k, _, v in _fields(violation)}
                out.append((parts.get(1, ""), parts.get(2, "")))
    return out


def sent_headers(request: dict) -> dict:
    """A recorded request's headers, by lower-cased name."""
    return {k.lower(): v for k, v in request["headers"].items()}
