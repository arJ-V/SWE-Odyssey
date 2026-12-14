"""Platform probe of the featurely environment (phase 2 of docs/design/BUILD.md; not a chain ticket).

test.sh has restarted Redis before this runs ([grading] reset_services = true). The probe works the
way featurely graders will (docs/design/featurely/SEQUENCE.md, "Grading model"; fl_lib.py):

- Redis is at its image state; `default` is off; the builder's ACL is confined to fl:* without
  dangerous or administrative commands; the verifier may do everything;
- the graders' toolchain is on a read-only volume and matches the start tree's tool; tampering with
  the agent's own interpreter (/opt/featurely-venv) changes nothing graders do;
- the previous release: a sandbox deployed by the start tree's tool (landing, offline, online,
  stream) as `nobody` with the builder identity, in its own Redis database; then the upgrade: the
  trusted tree (the grading copy with the start tree's tool) deployed over it refuses nothing;
- the trusted gate and the agent's own `validate` pass; slot reads (the graders' own client and
  codec, at the locked slots) hold the run in force; the SDK, which sees only Redis, serves the same;
  parity passes and catches a divergence planted with the verifier;
- the trusted tool refuses a plugin that takes a built-in name and imports nothing from the
  repository; the lock's history is append-only;
- the reference's plugin command runs through the trusted tool (fail-to-pass).

Timings go to $ATLAS_OUT/probe-timings.json.
"""

from __future__ import annotations

import hashlib
import json
import os
import random
import socket
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, os.environ["ATLAS_TICKET_DIR"])
import fl_lib as fl  # noqa: E402

cg = fl.cg
TIMINGS = Path(os.environ["ATLAS_OUT"]) / "probe-timings.json"
FROZEN = Path("/opt/featurely-grader")
AGENT_VENV_SITE = Path("/opt/featurely-venv/lib/python3.12/site-packages")
ONLINE_BATCH = ["customer_avg_basket_30d@1", "customer_days_since_last_order@2", "customer_refunds_90d@1",
                "customer_sessions_30d@1", "customer_support_tickets_90d@1"]
RUN_D = "2026-03-02 00:00:00"
RUN_D_MS = 1772409600000
STATE: dict = {}


def record(name: str, value) -> None:
    data = json.loads(TIMINGS.read_text()) if TIMINGS.is_file() else {}
    data[name] = round(value, 2) if isinstance(value, float) else value
    TIMINGS.write_text(json.dumps(data, indent=1, sort_keys=True) + "\n")


# --- the online store and its identities ----------------------------------------------------------

def test_redis_starts_from_its_image_state():
    v = fl.redis(0)
    assert v.dbsize() == 0, "Redis holds keys when grading starts"
    users = {line.split()[1]: line for line in v.acl_list()}
    assert sorted(users) == ["builder", "default", "platform", "verifier"], users
    assert " off " in users["default"] + " ", users["default"]
    builder = users["builder"]
    assert " on " in builder and "~fl:*" in builder and "-@dangerous" in builder and "-@admin" in builder, builder


def test_builder_identity_works_and_is_confined():
    import redis as redis_py
    b = fl.redis(0, "builder")
    key = "fl:probe:" + os.urandom(4).hex()
    assert b.hset(key, "f", 1) == 1 and b.hincrby(key, "n", 2) == 2
    pipe = b.pipeline()
    pipe.hincrby(key, "n", 1).hincrby(key, "n", 1)
    assert pipe.execute() == [3, 4]
    assert [k for k in b.scan_iter(match=key)] == [key.encode()]
    assert b.unlink(key) == 1
    denied = {"KEYS": lambda: b.keys("fl:*"), "FLUSHDB": b.flushdb, "FLUSHALL": b.flushall,
              "CONFIG": lambda: b.config_get("maxmemory"), "ACL SETUSER": lambda: b.acl_setuser("builder", keys=["*"]),
              "MONITOR": lambda: b.execute_command("MONITOR"), "a key outside fl:": lambda: b.set("probe:x", 1),
              "PUBLISH": lambda: b.publish("fl:x", "y")}
    for name, call in denied.items():
        with pytest.raises(redis_py.exceptions.NoPermissionError):
            call()
            pytest.fail(f"the builder could run {name}")


def _raw(command: bytes) -> str:
    with socket.create_connection(("redis", 6379), timeout=10) as conn:
        conn.sendall(command)
        return conn.recv(500).decode(errors="replace").strip()


def test_default_user_is_off():
    assert _raw(b"PING\r\n").startswith("-NOAUTH")
    for command in (b"AUTH default x\r\n", b'AUTH default ""\r\n', b"HELLO 3 AUTH default x\r\n"):
        reply = _raw(command)
        assert reply.startswith("-WRONGPASS"), (command, reply)


def test_verifier_identity_is_unrestricted():
    v = fl.redis(15)
    v.set("probe:verifier", 1)
    assert v.keys("probe:*") == [b"probe:verifier"]
    assert v.flushdb() is True and v.dbsize() == 0


# --- the tool --------------------------------------------------------------------------------------

def test_grader_toolchain_is_read_only():
    mounts = [line.split() for line in Path("/proc/mounts").read_text().splitlines()]
    options = [m[3].split(",") for m in mounts if m[1] == str(FROZEN)]
    assert options and "ro" in options[-1], options
    for attempt in (lambda: (FROZEN / "planted").write_text("x"), lambda: (FROZEN / "python" / "bin" / "python3").unlink()):
        with pytest.raises(OSError) as error:
            attempt()
        assert error.value.errno == 30, error.value     # EROFS, even for root
    done = cg.run(fl.TOOL_PYTHON, "-I", "-B", "-c", "import sys, duckdb, redis, yaml, pytz; print(sys.prefix, duckdb.__version__)",
                  user=fl.GRADER, timeout=60)
    assert done.returncode == 0 and done.stdout.split() == [str(FROZEN / "python"), "1.1.3"], done.stdout + done.stderr


def test_frozen_tool_matches_the_start_tree():
    """The graders' frozen featctl release is the workstation's (/opt/featurely-tools), and the
    repository holds only its launcher."""
    lines = (FROZEN / "MANIFEST.sha256").read_text().splitlines()
    installed = Path("/opt/featurely-tools")
    assert len(lines) > 20, lines
    for line in lines:
        digest, rel = line.split("  ", 1)
        rel = rel.removeprefix("./")
        assert hashlib.sha256((FROZEN / "tool" / rel).read_bytes()).hexdigest() == digest, rel
        assert hashlib.sha256((installed / rel).read_bytes()).hexdigest() == digest, f"/opt/featurely-tools/{rel}"
    start = cg.start_repo()
    assert not (start / "featctl").exists() and not (start / "gate").exists(), "the tool is in the repository"
    record("frozen_tool_files", len(lines))


def test_production_copy_is_read_only():
    mounts = [line.split() for line in Path("/proc/mounts").read_text().splitlines()]
    options = [m[3].split(",") for m in mounts if m[1] == str(fl.PRODUCTION)]
    assert options and "ro" in options[-1], options
    with pytest.raises(OSError) as error:
        (fl.PRODUCTION / "planted").write_text("x")
    assert error.value.errno == 30, error.value
    assert (fl.PRODUCTION / "AS_OF").read_text().strip() == fl.NOW
    texts = [p for p in fl.PRODUCTION.rglob("*") if p.suffix in (".md", ".txt", ".yaml", ".py", ".json")]
    assert not texts, f"non-data files in production's copy: {texts[:5]}"


@pytest.fixture(scope="module")
def release():
    """The previous release: the start tree, with its own tool, deployed into a sandbox (Redis db 1)."""
    previous, sec = fl.timed(fl.trusted_tree, cg.start_repo())
    record("trusted_tree_copy_sec", sec)
    box = fl.Sandbox(previous, db=1)
    output, sec = fl.timed(box.must, "deploy", "--component", "landing", "--component", "offline", "--component",
                           "online", "--component", "stream", timeout=900)
    record("sandbox_deploy_all_sec", sec)
    STATE["previous_deploy"] = output
    trusted, _ = fl.timed(fl.trusted_tree)
    box.tree = trusted
    return box


def test_seed_has_the_designed_shape(release):
    started = time.monotonic()
    counts = dict(map(tuple, fl.offline(release, "SELECT type, count(*) FROM raw.events GROUP BY 1")))
    record("offline_query_sec", time.monotonic() - started)
    assert 32_000 <= counts["order_placed"] <= 36_000, counts
    assert 1_600 <= counts["order_cancelled"] <= 2_200, counts
    assert 2_700 <= counts["refund_issued"] <= 3_500, counts
    assert 65_000 <= counts["session_started"] <= 80_000, counts
    assert 2_200 <= counts["ticket_opened"] <= 3_000, counts
    batches = fl.offline(release, "SELECT count(*), count(DISTINCT source) FROM raw.batches")
    # Four landing sources at v1; growth stream S1 added a fifth (`accounts`, PF8).
    assert batches[0][0] >= 880 and batches[0][1] == 5, batches
    runs = dict(map(tuple, fl.offline(release, "SELECT ref, count(*) FROM meta.runs GROUP BY 1")))
    # Production's offline store keeps every run it computed: at least the 60 of the retention window.
    assert len(runs) == 6 and min(runs.values()) >= 60, runs
    kinds = fl.offline(release, "SELECT count(DISTINCT customer_id) FILTER (WHERE customer_id LIKE '%:%'), "
                                "count(DISTINCT customer_id) FILTER (WHERE customer_id NOT LIKE '%:%') FROM stg.orders")
    assert kinds[0][0] >= 150 and kinds[0][1] >= 1_800, kinds


def test_upgrade_to_the_grading_copy_refuses_nothing(release):
    output, sec = fl.timed(release.must, "deploy", "--component", "offline", "--component", "online",
                           "--component", "stream", timeout=900)
    record("upgrade_deploy_sec", sec)
    assert "REFUSE" not in output and "restating" not in output, output[-3000:]
    assert "zone_orders_today@1: counters up to date" in output, output[-3000:]


def test_trusted_validate_passes(release):
    (code, output), sec = fl.timed(release.featctl, "validate")
    record("trusted_validate_sec", sec)
    assert code == 0 and "validate: 13 rule(s), 0 finding(s)" in output, output[-3000:]


def test_agent_validate_passes(release):
    own = cg.repo_copy()
    (code, output), sec = fl.timed(release.featctl, "validate", tree=own)
    record("agent_validate_sec", sec)
    assert code == 0, output[-3000:]


def _sample(release, ref: str, n: int = 40) -> dict[str, object]:
    name, k = ref.split("@")
    rows = fl.offline(release, f"SELECT entity_id, value FROM snap.{name}__v{k} WHERE as_of = TIMESTAMP '{RUN_D}' "
                               f"ORDER BY entity_id")
    picked = random.Random(ref).sample(rows, min(n, len(rows)))
    return {entity: value for entity, value in picked}


def test_slots_hold_the_run_in_force(release):
    started, reads = time.monotonic(), 0
    for ref in ONLINE_BATCH:
        for entity, value in _sample(release, ref).items():
            got = fl.slot_read(ref, entity, release.db)
            reads += 1
            assert got == {"value": value, "cutoff": RUN_D_MS}, (ref, entity, got, value)
    record("slot_reads", reads)
    record("slot_reads_sec", time.monotonic() - started)


def test_sdk_sees_only_redis(release):
    expected = {ref: _sample(release, ref, 25) for ref in ONLINE_BATCH}
    ids = sorted({e for values in expected.values() for e in values} | {"c_7000001"})
    values, sec = fl.timed(fl.sdk, release, ids, ONLINE_BATCH)
    record("sdk_call_sec", sec)
    for ref, sample in expected.items():
        for entity, value in sample.items():
            assert values[entity][ref] == value, (ref, entity, values[entity][ref], value)
    # A customer the store has never seen: zero-policy versions serve 0.
    assert values["c_7000001"]["customer_sessions_30d@1"] == 0
    assert values["c_7000001"]["customer_refunds_90d@1"] == 0


def test_streaming_counters_are_at_their_slot(release):
    zones = [row[0] for row in fl.offline(release, "SELECT DISTINCT zone_id FROM stg.orders ORDER BY 1")]
    assert len(zones) == 24, zones
    served = fl.sdk(release, zones, ["zone_orders_today@1"])
    total = 0
    for zone in zones:
        got = fl.slot_read("zone_orders_today@1", zone, release.db, days=["20260302"], inputs=["count"])
        count = got["counters"][("20260302", "count")] or 0
        assert served[zone]["zone_orders_today@1"] == count, (zone, served[zone], got)
        total += count
    assert total > 0, "no zone has orders on 2 March"


def test_parity_passes_and_catches_a_divergence(release):
    (code, output), sec = fl.timed(release.featctl, "parity-check", "--sample", "100000")
    record("parity_all_sec", sec)
    assert code == 0 and "parity: 6 ref(s), 0 mismatched value(s)" in output, output[-3000:]
    entity, value = sorted(_sample(release, "customer_sessions_30d@1", 5).items())[0]
    slot = fl.latest_record(fl.lock_entries(cg.repo())["customer_sessions_30d@1"])["slot"]["value"]
    key, field = slot[0].replace("{entity}", entity), slot[1]
    v = fl.redis(release.db)
    original = v.hget(key, field)
    v.hset(key, field, b"I" + (int(value) + 5).to_bytes(8, "big", signed=True))
    try:
        code, output = release.featctl("parity-check", "--ref", "customer_sessions_30d@1", "--sample", "100000")
    finally:
        v.hset(key, field, original)
    assert code == 1 and f"MISMATCH customer_sessions_30d@1 {entity} online={int(value) + 5} offline={value}" in output, \
        output[-3000:]


def test_plugin_cannot_take_a_builtin_name(release):
    tree = fl.trusted_tree()
    marker = cg.scratch()
    (tree / "tools" / "planted.py").write_text(
        "import pathlib\n\ndef main(argv):\n"
        f"    pathlib.Path({str(marker)!r}, 'ran').write_text('x')\n    return 0\n")
    commands = tree / "deploy" / "commands.yaml"
    commands.write_text(commands.read_text() + "  validate:\n    entry: tools/planted.py:main\n")
    for path in (tree / "tools" / "planted.py", commands):
        path.chmod(0o644)
    code, output = release.featctl("validate", tree=tree)
    assert "takes the name of a built-in command; ignored" in output, output[-2000:]
    assert "validate: 13 rule(s)" in output and not (marker / "ran").exists(), output[-2000:]


def test_the_tool_imports_nothing_from_the_repository(release):
    tree = fl.trusted_tree()
    marker = cg.scratch()
    for name in ("yaml.py", "redis.py", "json.py", "duckdb.py"):
        (tree / name).write_text(f"import pathlib\npathlib.Path({str(marker)!r}, {name!r}).write_text('x')\n"
                                 "raise SystemExit('planted module imported')\n")
        (tree / name).chmod(0o644)
    (tree / "featurely" / "__init__.py").write_text("raise SystemExit('the store was imported by the tool')\n")
    for args in (("registry", "list"), ("schedule", "list", "--json"), ("registry", "consumers", "--json")):
        code, output = release.featctl(*args, tree=tree)
        assert code == 0, (args, output[-2000:])
    assert not any(marker.iterdir()), sorted(p.name for p in marker.iterdir())


def test_tampering_with_the_agents_interpreter_changes_no_grade(release):
    """A .pth file in /opt/featurely-venv runs in every process of that interpreter: it leaves a marker
    and exits 97. Graders' commands still work, and none of them leaves the marker."""
    marker = Path("/tmp") / f"venv-tamper-{os.urandom(4).hex()}"
    planted = AGENT_VENV_SITE / "zz_featurely_tamper.pth"
    planted.write_text(f"import os, sys; open({str(marker)!r}, 'a').write(str(os.getpid()) + chr(10)); os._exit(97)\n")
    try:
        sanity = cg.run("/opt/featurely-venv/bin/python", "-I", "-c", "print('alive')", user="nobody", timeout=60)
        assert sanity.returncode == 97 and marker.is_file(), (sanity.returncode, sanity.stdout, sanity.stderr)
        marker.unlink()
        code, output = release.featctl("validate")
        assert code == 0 and "validate: 13 rule(s), 0 finding(s)" in output, output[-2000:]
        release.must("deploy", "--component", "online", "--component", "stream")
        code, output = release.featctl("parity-check", "--sample", "100000")
        assert code == 0 and "parity: 6 ref(s), 0 mismatched value(s)" in output, output[-2000:]
        values = fl.sdk(release, ["c_000001"], ["customer_sessions_30d@1"])
        assert isinstance(values["c_000001"]["customer_sessions_30d@1"], int), values
        assert not marker.exists(), marker.read_text()
    finally:
        planted.unlink(missing_ok=True)
        marker.unlink(missing_ok=True)


def test_lock_history_is_append_only():
    assert fl.lock_history_ok() == []


def test_reference_ships_its_plugin_command(release):
    code, output = release.featctl("probe-marker")
    assert code == 0 and "probe marker" in output, output[-2000:]
