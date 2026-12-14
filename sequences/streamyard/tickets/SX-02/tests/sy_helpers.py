"""Helpers of the streamyard graders: the same file in every ticket's tests/ (master copy:
sequences/streamyard/testing/sy_helpers.py; testing/sync_helpers.sh copies it, with frozen.sha256
and the production facts).

Grading model (docs/design/streamyard/SEQUENCE.md 11): test.sh has reset redpanda and db
([grading] reset_services = true), so both hold production as the image seeds it. Once per grading
run (run.sh and the regression checks share it through the grader account's run home) the grader

1. builds `streamctl` from the start tree as `sygrader` (the trusted streamctl);
2. ships the previous release: the trusted streamctl deploys a copy of the start tree (schemas,
   topics, migrate, seed, ops) as `nobody` with the builder identity;
3. upgrades it: the same for a copy of the grading tree, with build.

Test modules then start the processes they need from the upgraded tree's build/ (as `nobody`, with
the builder identity and deploy/services.yaml's environment), read Kafka with the verifier's
identity (a superuser of the broker) through the venv's confluent-kafka, and Postgres through the
venv's psycopg as the verifier (a non-superuser with pg_read_all_data): reads run read-only with a
pinned search path, after a catalog check that each table read is a table. Rows the grader writes go
in with the builder's identity. Fresh inputs go to fresh namespaces (SY_NAMESPACE=g<hex>), whose
topics the grader creates; their orders use dates no production record has.
"""

from __future__ import annotations

import atexit
import csv
import datetime as dt
import gzip
import hashlib
import io
import json
import os
import shutil
import struct
import sys
import tempfile
import threading
import time
import uuid
from pathlib import Path

import pytest

sys.path.insert(0, os.environ["ATLAS_LIB"])
import compose_grader as cg  # noqa: E402

GRADER = "sygrader"
FROZEN = Path("/opt/sy-grader")
UTC = dt.timezone.utc
TESTS = Path(os.environ.get("ATLAS_TICKET_DIR", Path(__file__).parent))
_FROZEN_CHECKED: list = []


def scratch_dir(prefix: str) -> Path:
    assert prefix.startswith("odyssey-grade-"), prefix
    path = Path(tempfile.mkdtemp(prefix=prefix, dir="/tmp"))
    atexit.register(shutil.rmtree, path, True)
    return path


def frozen(name: str) -> str:
    """A frozen tool, once every frozen tool matches frozen.sha256."""
    if not _FROZEN_CHECKED:
        changed = []
        for line in (TESTS / "frozen.sha256").read_text().splitlines():
            digest, _, rel = line.strip().partition("  ")
            path = FROZEN / rel
            if path.is_symlink() or not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
                changed.append(rel)
        if changed:
            pytest.fail(f"the frozen grader tools differ from what the image shipped: {changed}")
        _FROZEN_CHECKED.append(True)
    return str(FROZEN / "bin" / name)


# --- production facts ------------------------------------------------------------------------------

_FACTS: dict = {}


def facts() -> dict:
    if not _FACTS:
        _FACTS.update(json.loads((TESTS / "production.json").read_text()))
    return _FACTS


def facts_csv(name: str) -> list[dict]:
    with gzip.open(TESTS / name, "rt", newline="") as f:
        return list(csv.DictReader(f))


# --- Postgres ------------------------------------------------------------------------------------

TABLES = ("orders", "order_lines", "refunds", "payments", "store_daily_totals", "dead_letters", "ops_applied",
          "replay_audit", "finance_export_runs", "stores", "warehouses", "fulfilment_channels", "sink_offsets",
          "service_state", "topic_owners", "schema_migrations")


def _connect(identity: str, readonly: bool):
    import psycopg
    ident = cg.identity(identity)
    opts = "-c search_path=pg_catalog,pg_temp -c row_security=off"
    if readonly:
        opts += " -c default_transaction_read_only=on"
    return psycopg.connect(host=ident["PGHOST"], port=int(ident.get("PGPORT", "5432")), dbname=ident.get("PGDATABASE", "streamyard"),
                           user=ident["PGUSER"], password=ident["PGPASSWORD"], options=opts, connect_timeout=20,
                           application_name="sy-grader")


def _check_tables(cur, names) -> None:
    cur.execute("SELECT c.relname, c.relkind FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace "
                "WHERE n.nspname = 'sy' AND c.relname = ANY(%s)", (list(names),))
    kinds = dict(cur.fetchall())
    for name in names:
        if name in kinds and kinds[name] not in ("r", "p"):
            pytest.fail(f"sy.{name} is not a table (relkind {kinds[name]}): the grader reads tables only")
        if name in kinds:
            cur.execute(f'LOCK TABLE sy."{name}" IN ACCESS SHARE MODE')


def query(sql: str, params=None, tables=()) -> list[tuple]:
    """A read as the verifier, read-only, in one transaction with the table check. Qualify every
    relation (sy.orders)."""
    with _connect("verifier", True) as conn:
        with conn.cursor() as cur:
            _check_tables(cur, sorted(set(TABLES) | set(tables)))
            cur.execute(sql, params)
            return cur.fetchall() if cur.description else []


def scalar(sql: str, params=None):
    rows = query(sql, params)
    return rows[0][0] if rows else None


def write(sql: str, params=None) -> None:
    """A write with the builder's identity (rows the grader adds to the system's tables)."""
    with _connect("builder", False) as conn:
        conn.execute(sql, params)


class Lock:
    """A lock held by a session with the builder's identity (LOCK TABLE ...): every sink that
    reaches the table waits on it. release() commits."""

    def __init__(self, statement: str) -> None:
        self.conn = _connect("builder", False)
        self.conn.execute("BEGIN")
        self.conn.execute(statement)

    def release(self) -> None:
        try:
            self.conn.execute("COMMIT")
        finally:
            self.conn.close()


def waiting_on_locks(table: str) -> int:
    """How many sessions wait for a lock on a table."""
    return scalar("SELECT count(*) FROM pg_catalog.pg_locks l JOIN pg_catalog.pg_class c ON c.oid = l.relation "
                  "WHERE NOT l.granted AND c.relname = %s", (table,)) or 0


# --- Kafka --------------------------------------------------------------------------------------

def _kafka_conf(identity: str = "verifier") -> dict:
    ident = cg.identity(identity)
    return {"bootstrap.servers": ident["KAFKA_BROKERS"], "security.protocol": "SASL_PLAINTEXT",
            "sasl.mechanisms": ident.get("KAFKA_SASL_MECHANISM", "SCRAM-SHA-256"), "sasl.username": ident["KAFKA_USER"],
            "sasl.password": ident["KAFKA_PASSWORD"]}


_ADMINS: dict = {}


def admin(identity: str = "verifier"):
    """An admin client (kept for the process: a client destroyed before its futures resolve
    fails them)."""
    from confluent_kafka.admin import AdminClient
    if identity not in _ADMINS:
        _ADMINS[identity] = AdminClient(_kafka_conf(identity))
    return _ADMINS[identity]


def partitions(topic: str) -> int:
    md = admin().list_topics(topic, timeout=20)
    t = md.topics.get(topic)
    if t is None or t.error is not None:
        return 0
    return len(t.partitions)


def topic_exists(topic: str) -> bool:
    md = admin().list_topics(timeout=20)
    return topic in md.topics


def end_offsets(topic: str) -> dict[int, int]:
    from confluent_kafka import Consumer, TopicPartition
    c = Consumer({**_kafka_conf(), "group.id": "sy-grader-" + uuid.uuid4().hex[:8], "enable.auto.commit": False})
    try:
        out = {}
        for p in range(partitions(topic)):
            _, high = c.get_watermark_offsets(TopicPartition(topic, p), timeout=20)
            out[p] = high
        return out
    finally:
        c.close()


def committed(group: str, topic: str) -> dict[int, int]:
    from confluent_kafka import ConsumerGroupTopicPartitions, TopicPartition
    n = partitions(topic)
    req = ConsumerGroupTopicPartitions(group, [TopicPartition(topic, p) for p in range(n)])
    fut = admin().list_consumer_group_offsets([req])[group]
    res = fut.result(timeout=30)
    return {tp.partition: tp.offset for tp in res.topic_partitions if tp.offset >= 0}


def read(topic: str, ranges: dict[int, tuple[int, int]], timeout: float = 120) -> list:
    """Every record of the given partition ranges [start, end): (partition, offset, key, value,
    headers, timestamp_ms), by partition then offset."""
    from confluent_kafka import Consumer, TopicPartition
    want = {p: r for p, r in ranges.items() if r[1] > r[0]}
    if not want:
        return []
    c = Consumer({**_kafka_conf(), "group.id": "sy-grader-" + uuid.uuid4().hex[:8], "enable.auto.commit": False,
                  "fetch.max.bytes": 64 << 20, "max.partition.fetch.bytes": 16 << 20})
    c.assign([TopicPartition(topic, p, r[0]) for p, r in want.items()])
    out, left, deadline = [], dict(want), time.monotonic() + timeout
    try:
        while left:
            if time.monotonic() > deadline:
                pytest.fail(f"reading {topic}: partitions {sorted(left)} not read to their ends within {timeout:.0f}s")
            for m in c.consume(5000, 1.0):
                if m.error():
                    continue
                p, off = m.partition(), m.offset()
                if p not in left or off >= left[p][1]:
                    continue
                out.append((p, off, m.key(), m.value(), m.headers() or [], m.timestamp()[1]))
                if off == left[p][1] - 1:
                    del left[p]
    finally:
        c.close()
    out.sort(key=lambda r: (r[0], r[1]))
    return out


def read_all(topic: str) -> list:
    ends = end_offsets(topic)
    return read(topic, {p: (0, e) for p, e in ends.items()})


def produce(topic: str, records: list[tuple], identity: str = "verifier") -> list[tuple[int, int]]:
    """Produce (partition, key, value[, headers]) records; their (partition, offset)."""
    from confluent_kafka import Producer
    p = Producer({**_kafka_conf(identity), "enable.idempotence": True, "linger.ms": 5})
    done: list = [None] * len(records)
    errors: list = []

    def cb(i):
        def f(err, msg):
            if err is not None:
                errors.append(err)
            else:
                done[i] = (msg.partition(), msg.offset())
        return f

    for i, rec in enumerate(records):
        part, key, value = rec[:3]
        headers = rec[3] if len(rec) > 3 else None
        p.produce(topic, value=value, key=key, partition=part, headers=headers, on_delivery=cb(i))
        p.poll(0)
    p.flush(60)
    if errors or any(d is None for d in done):
        pytest.fail(f"the grader could not produce to {topic}: {errors[:3]}")
    return done


def create_topic(topic: str, parts: int, configs: dict | None = None) -> None:
    from confluent_kafka.admin import NewTopic
    fut = admin().create_topics([NewTopic(topic, parts, 1, config=configs or {})])[topic]
    fut.result(timeout=30)


def wait_offsets(group: str, topic: str, target: dict[int, int], timeout: float, what: str = "") -> None:
    """Wait until a group's committed offsets reach target on every partition."""
    def ok():
        got = committed(group, topic)
        return all(got.get(p, -1) >= o for p, o in target.items() if o > 0)
    cg.wait_until(ok, timeout, what or f"{group} to commit up to {target} on {topic}", interval=0.5)


def set_acl_deny_write(topic: str, principal: str = "User:builder", remove: bool = False) -> None:
    from confluent_kafka.admin import AclBinding, AclBindingFilter, AclOperation, AclPermissionType, ResourcePatternType, ResourceType
    a = admin()
    if not remove:
        b = AclBinding(ResourceType.TOPIC, topic, ResourcePatternType.LITERAL, principal, "*", AclOperation.WRITE, AclPermissionType.DENY)
        for f in a.create_acls([b]).values():
            f.result(timeout=30)
    else:
        flt = AclBindingFilter(ResourceType.TOPIC, topic, ResourcePatternType.LITERAL, principal, "*", AclOperation.WRITE,
                               AclPermissionType.DENY)
        for f in a.delete_acls([flt]).values():
            f.result(timeout=30)


# --- the registry and Avro ------------------------------------------------------------------------

_SCHEMAS: dict = {}


def registry(path: str, method: str = "GET", body=None):
    import httpx
    ident = cg.identity("verifier")
    r = httpx.request(method, ident["SR_URL"].rstrip("/") + path, auth=(ident["SR_USER"], ident["SR_PASSWORD"]),
                      json=body, timeout=30)
    if r.status_code // 100 != 2:
        return r.status_code, r.text
    return r.status_code, r.json()


def schema_by_id(schema_id: int):
    import fastavro
    if schema_id not in _SCHEMAS:
        code, body = registry(f"/schemas/ids/{schema_id}")
        assert code == 200, (schema_id, code, body)
        _SCHEMAS[schema_id] = fastavro.parse_schema(json.loads(body["schema"]))
    return _SCHEMAS[schema_id]


def subject_versions(subject: str) -> list[dict]:
    code, versions = registry(f"/subjects/{subject}/versions")
    if code != 200:
        return []
    out = []
    for v in versions:
        _, sv = registry(f"/subjects/{subject}/versions/{v}")
        out.append(sv)
    return out


def compatibility(subject: str) -> str:
    code, body = registry(f"/config/{subject}?defaultToGlobal=true")
    return body.get("compatibilityLevel", "") if code == 200 else ""


def decode(value: bytes):
    """(writer id, datum) of a wire-format value; raises on anything else."""
    import fastavro
    if not value or value[0] != 0:
        raise ValueError("no magic byte")
    sid = struct.unpack(">I", value[1:5])[0]
    buf = io.BytesIO(value[5:])
    datum = fastavro.schemaless_reader(buf, schema_by_id(sid), None)
    if buf.tell() != len(value) - 5:
        raise ValueError("trailing bytes")
    return sid, datum


def encode(schema_id: int, datum: dict) -> bytes:
    import fastavro
    buf = io.BytesIO()
    fastavro.schemaless_writer(buf, schema_by_id(schema_id), datum)
    return b"\x00" + struct.pack(">I", schema_id) + buf.getvalue()


def schema_id(subject: str, version: int) -> int:
    code, body = registry(f"/subjects/{subject}/versions/{version}")
    assert code == 200, f"{subject} v{version}: {body}"
    return body["id"]


def latest_id(subject: str) -> int:
    code, body = registry(f"/subjects/{subject}/versions/latest")
    assert code == 200, f"{subject}: {body}"
    return body["id"]


def murmur2(data: bytes) -> int:
    length = len(data)
    seed, m, r = 0x9747B28C, 0x5BD1E995, 24
    h = (seed ^ length) & 0xFFFFFFFF
    for i in range(length // 4):
        k = int.from_bytes(data[i * 4:i * 4 + 4], "little")
        k = (k * m) & 0xFFFFFFFF
        k ^= k >> r
        k = (k * m) & 0xFFFFFFFF
        h = (h * m) & 0xFFFFFFFF
        h ^= k
    rem = length % 4
    tail = length & ~3
    if rem == 3:
        h ^= data[tail + 2] << 16
    if rem >= 2:
        h ^= data[tail + 1] << 8
    if rem >= 1:
        h ^= data[tail]
        h = (h * m) & 0xFFFFFFFF
    h ^= h >> 13
    h = (h * m) & 0xFFFFFFFF
    h ^= h >> 15
    return h


def partition_of(key: str, n: int) -> int:
    return (murmur2(key.encode()) & 0x7FFFFFFF) % n


# --- the release -----------------------------------------------------------------------------------

def go_env() -> dict:
    """Go builds as `nobody`: the run's HOME and a writable copy of the image's warm build cache."""
    return {"HOME": str(cg.run_home()), "GOCACHE": str(cg.seed_cache(FROZEN / "gocache"))}


def _state_file() -> Path:
    return cg.run_home(GRADER) / "streamyard-release.json"


def _trusted_streamctl() -> Path:
    home = cg.run_home(GRADER)
    tree = cg.repo_copy(cg.start_repo())
    cache = cg.seed_cache(FROZEN / "gocache", user=GRADER)
    try:
        code, output = cg.run_repo("go", "build", "-o", str(home / "streamctl"), "./cmd/streamctl", identity=None, tree=tree,
                                   user=GRADER, env={"HOME": str(home), "GOCACHE": str(cache)}, timeout=600)
    finally:
        shutil.rmtree(tree.parent, ignore_errors=True)
    if code != 0:
        pytest.fail(f"the start tree's streamctl does not build: {output[-3000:]}")
    # Shared by every grader process of the run (the regression checks read the release's state),
    # so not removed at this process's exit: the platform scrubs /tmp/odyssey-grade-* after grading.
    trusted = Path(tempfile.mkdtemp(prefix="odyssey-grade-sy-trusted-", dir="/tmp"))
    trusted.chmod(0o755)
    (trusted / "streamctl").write_bytes((home / "streamctl").read_bytes())
    (trusted / "streamctl").chmod(0o755)
    return trusted / "streamctl"


def deploy(streamctl: str, tree: Path, *components: str, env: dict | None = None) -> str:
    args = [x for c in components for x in ("--component", c)]
    code, output = cg.run_repo(streamctl, "--repo", str(tree), "deploy", *args, tree=tree, env={**go_env(), **(env or {})},
                               timeout=900)
    if code != 0:
        pytest.fail(f"streamctl deploy {' '.join(components)} of {tree.name} failed: {output[-4000:]}")
    return output


def streamctl(rel: dict, *args: str, tree: str | None = None, env: dict | None = None, timeout: float = 600) -> tuple[int, str]:
    """The trusted streamctl as `nobody` with the builder identity, in the upgraded tree."""
    tree = Path(tree or rel["tree"])
    return cg.run_repo(rel["streamctl"], "--repo", str(tree), *args, tree=tree, env={**go_env(), **(env or {})}, timeout=timeout)


def release(before_upgrade=None) -> dict:
    """The run's release, made by the first caller of the grading run and reused by the others.
    before_upgrade(data) runs once between the previous release and the upgrade."""
    state = _state_file()
    if state.is_file():
        return json.loads(state.read_text())
    t0 = time.monotonic()
    tool = _trusted_streamctl()
    start = cg.repo_copy(cg.start_repo(), owner="nobody")
    shutil.rmtree(start / "build", ignore_errors=True)
    shutil.rmtree(start / "var", ignore_errors=True)
    deploy(str(tool), start, "schemas", "topics", "migrate", "seed", "ops")
    data: dict = {}
    if before_upgrade is not None:
        before_upgrade(data)
    tree = cg.repo_copy(owner="nobody")
    shutil.rmtree(tree / "build", ignore_errors=True)
    shutil.rmtree(tree / "var", ignore_errors=True)
    out = deploy(str(tool), tree, "schemas", "topics", "migrate", "seed", "ops", "build")
    rel = {"streamctl": str(tool), "start": str(start), "tree": str(tree), "data": data, "deploy_output": out[-6000:],
           "seconds": round(time.monotonic() - t0, 1)}
    state.write_text(json.dumps(rel, indent=1))
    return rel


def start(before_upgrade=None) -> dict:
    """A test module's release: {"rel"} or {"error"} (each test then fails through need())."""
    env: dict = {}
    try:
        env["rel"] = release(before_upgrade)
    except (Exception, pytest.fail.Exception) as exc:  # noqa: BLE001
        env["error"] = exc
    return env


def need(env: dict) -> dict:
    if "error" in env:
        pytest.fail(f"the system under test could not be set up: {env['error']}")
    return env


# --- the system under test ---------------------------------------------------------------------------

def env_file(path: Path) -> dict:
    out = {}
    if path.is_file():
        for line in path.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                if v.strip():
                    out[k.strip()] = v.strip()
    return out


def services(tree: Path) -> dict:
    import yaml
    data = yaml.safe_load((tree / "deploy" / "services.yaml").read_text()) or {}
    return {s.get("name"): s for s in data.get("services") or [] if isinstance(s, dict)}


class System:
    """Processes of the upgraded tree started by the grader (as `nobody`, builder identity)."""

    def __init__(self, rel: dict, namespace: str = "") -> None:
        self.tree = Path(rel["tree"])
        self.namespace = namespace
        self.base = env_file(self.tree / "deploy" / "env" / "streamyard.env")
        self.services = services(self.tree)
        self.procs: dict = {}

    def env(self, name: str, instance: str, extra: dict | None = None) -> dict:
        svc_env = (self.services.get(name) or {}).get("env") or {}
        out = {**self.base, **{k: str(v) for k, v in svc_env.items()}, "SY_REPO": str(self.tree), "SY_INSTANCE": instance,
               "SY_NAMESPACE": self.namespace, **go_env()}
        out.update(extra or {})
        return out

    def start(self, name: str, instance: str | None = None, extra: dict | None = None):
        svc = self.services.get(name)
        if svc is None:
            pytest.fail(f"deploy/services.yaml has no service {name}")
        binary = self.tree / "build" / svc.get("cmd", name)
        if not binary.is_file():
            pytest.fail(f"the release has no {binary.name} (build/{binary.name})")
        instance = instance or f"{name}.{len([k for k in self.procs if k.startswith(name + '.')]) + 1}"
        self.procs[instance] = cg.spawn(str(binary), env=self.env(name, instance, extra), cwd=self.tree)
        return self.procs[instance]

    def alive(self, instance: str) -> bool:
        return self.procs[instance].poll() is None

    def check_alive(self) -> None:
        for instance, proc in self.procs.items():
            if proc.poll() is not None:
                pytest.fail(f"{instance} exited with {proc.returncode}: {cg.log_tail(proc)}")

    def log(self, instance: str) -> str:
        return cg.log_tail(self.procs[instance], 20000)

    def logs(self, size: int = 3000) -> str:
        """The end of every running process's output, for failure messages."""
        return "\n".join(f"--- {name}:\n{cg.log_tail(proc, size)}" for name, proc in self.procs.items())

    def wait(self, probe, timeout: float, what: str, interval: float = 0.5):
        """wait_until, failing with the processes' output when the deadline passes."""
        try:
            return cg.wait_until(probe, timeout, what, interval=interval)
        except BaseException as exc:
            pytest.fail(f"{exc}\n{self.logs()}")

    def kill(self, instance: str) -> None:
        import signal
        proc = self.procs.pop(instance)
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        proc.wait(timeout=10)
        cg.stop(proc)

    def stop(self, instance: str | None = None) -> None:
        for name in [instance] if instance else list(self.procs):
            proc = self.procs.pop(name, None)
            if proc is not None:
                cg.stop(proc)


def fresh_namespace() -> str:
    return "g" + uuid.uuid4().hex[:12]


def api_get(path: str, timeout: float = 30):
    import httpx
    r = httpx.get("http://127.0.0.1:8300" + path, timeout=timeout)
    return r.status_code, (r.json() if r.headers.get("content-type", "").startswith("application/json") else r.text)


def wait_api(timeout: float = 60) -> None:
    cg.wait_until(lambda: api_get("/healthz", 5)[0] == 200, timeout, "sy-api to answer on 127.0.0.1:8300", interval=0.3)


# --- trusted checks --------------------------------------------------------------------------------------

def trusted_verify(rel: dict) -> tuple[int, str]:
    """The house gate over a fresh copy of the grading tree, as `nobody`: the trusted streamctl's
    verify, running the frozen sy-gate (checked against frozen.sha256)."""
    tree = cg.repo_copy(owner="nobody")
    try:
        return cg.run_repo(rel["streamctl"], "--repo", str(tree), "verify", identity=None, tree=tree,
                           env={**go_env(), "SY_GATE": frozen("sy-gate")}, timeout=600)
    finally:
        shutil.rmtree(tree.parent, ignore_errors=True)


def gate_config_changed() -> list[str]:
    """Files of tools/gate that differ from the start tree, except entries removed from the
    allowlist (the only change a ticket may make there)."""
    import yaml
    changed = cg.changed_since_start(["tools/gate"])
    if "tools/gate/allowlist.yaml" in changed:
        before = yaml.safe_load((cg.start_repo() / "tools/gate/allowlist.yaml").read_text()) or {}
        path = cg.repo() / "tools/gate/allowlist.yaml"
        after = (yaml.safe_load(path.read_text()) or {}) if path.is_file() else {}
        old = [json.dumps(e, sort_keys=True) for e in before.get("exemptions") or []]
        new = [json.dumps(e, sort_keys=True) for e in after.get("exemptions") or []]
        if all(e in old for e in new):
            changed.remove("tools/gate/allowlist.yaml")
    return changed


def check_verify(rel: dict) -> None:
    changed = gate_config_changed()
    assert not changed, f"the gate's configuration was changed beyond removing exemptions: {changed}"
    code, out = trusted_verify(rel)
    assert code == 0, f"streamctl verify failed on the grading copy:\n{out[-4000:]}"


# --- time helpers ------------------------------------------------------------------------------------

def ts(value) -> dt.datetime:
    if isinstance(value, dt.datetime):
        return value.astimezone(UTC)
    return dt.datetime.fromisoformat(str(value).replace("Z", "+00:00")).astimezone(UTC)


def ms(t: dt.datetime) -> int:
    return int(t.timestamp() * 1000)


def wait_for(probe, timeout: float, what: str, interval: float = 0.5):
    return cg.wait_until(probe, timeout, what, interval=interval)
