"""cdcbridge graders' shared helpers (docs/design/cdcbridge/SEQUENCE.md 2.4, 8). One copy in every
ticket's tests/ (sequences/cdcbridge/testing/sync_tests.py keeps them equal).

A grading run prepares the system once, shared by run.sh and every regression check of the run
(state in run_home("cdcgrader")):

1. trusted builds, as `cdcbuild`, of the start tree and the grading copy: build inputs from
   ATLAS_START_REPO, sources (modules/*/src/main/{kotlin,resources}) from the tree being built, the
   graders' own JDK and Gradle and a seeded copy of their Gradle cache, nothing of the agent's
   environment; installs handed over to root-owned directories;
2. the production warehouse copied for the code under test; the start tree's deploy, then the
   grading copy's (an upgrade, as production does it), both as `nobody` with the builder identity;
3. the grading copy's `sync-once`, draining production's backlog.

Checks then write the shop as its own roles (shop_app, shop_migrator), run the grading copy's
cdcctl as `nobody`, and read a copy of the warehouse with the graders' DuckDB (external access
off). Nothing of the agent's runs as root or with the verifier's identity.
"""
from __future__ import annotations

import fcntl
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, os.environ["ATLAS_LIB"])
import compose_grader as cg  # noqa: E402

TOOLS = Path("/opt/cdc-grader")
PRODUCTION = Path("/srv/cdc-production/warehouse.duckdb")
JDK = TOOLS / "jdk"
GRADLE = TOOLS / "gradle" / "bin" / "gradle"
GATE = TOOLS / "cdc-gate.jar"
TESTS = Path(os.environ["ATLAS_TICKET_DIR"])
BUILD_FILES = ["settings.gradle.kts", "build.gradle.kts", "gradle.properties"]


# --- the shop ---------------------------------------------------------------------------------------

def _conninfo(role: str, db: str = "shop") -> dict:
    v = cg.identity("verifier")
    if role == "cdc_builder":
        password = cg.identity("builder")["PGPASSWORD"]
    else:
        password = v["PGPASSWORD"] if role == "verifier" else v[f"{role.upper()}_PASSWORD"]
    return dict(host=v.get("PGHOST", "db"), port=int(v.get("PGPORT", "5432")), dbname=db, user=role, password=password,
                sslmode="disable", passfile="/dev/null", options="-c search_path=pg_catalog,pg_temp -c statement_timeout=120000",
                connect_timeout=15)


def sql(statement: str, params=(), role: str = "shop_app", db: str = "shop", fetch: bool = True):
    """One statement as `role` (shop_app writes as the storefront; cdc_reader and verifier read)."""
    import psycopg
    with psycopg.connect(**_conninfo(role, db), autocommit=True) as conn:
        cur = conn.execute(statement, params)
        if fetch and cur.description is not None:
            return cur.fetchall()
        return None


def tx(statements, role: str = "shop_app"):
    """Several statements in one source transaction."""
    import psycopg
    with psycopg.connect(**_conninfo(role)) as conn:
        with conn.transaction():
            for statement, params in statements:
                conn.execute(statement, params)


def grader_slot(name: str) -> str:
    """A pgoutput slot of the grader's own (gt_*), created now, as the builder (it has REPLICATION)."""
    slot = f"gt_{name}"
    sql("SELECT pg_create_logical_replication_slot(%s, 'pgoutput')", (slot,), role="cdc_builder")
    return slot


def drop_grader_slots():
    for (slot,) in sql("SELECT slot_name::text FROM pg_replication_slots WHERE slot_name LIKE 'gt\\_%%' AND NOT active",
                       role="cdc_builder"):
        sql("SELECT pg_drop_replication_slot(%s)", (slot,), role="cdc_builder")


def now() -> str:
    return sql("SELECT clock_timestamp()::text", role="verifier")[0][0]


def wal_position() -> str:
    return sql("SELECT pg_current_wal_lsn()::text", role="verifier")[0][0]


def slots() -> dict:
    rows = sql("SELECT slot_name::text, confirmed_flush_lsn::text, restart_lsn::text FROM pg_replication_slots",
               role="verifier", db="postgres")
    return {r[0]: (r[1], r[2]) for r in rows}


def production_meta() -> dict:
    rows = sql("SELECT slot_name, confirmed_flush_lsn, restart_lsn FROM platform.production_meta", role="verifier", db="postgres")
    return {r[0]: (r[1], r[2]) for r in rows}


def lsn_value(text: str) -> int:
    hi, lo = text.split("/")
    return (int(hi, 16) << 32) + int(lo, 16)


# --- fresh ids --------------------------------------------------------------------------------------

def fresh_id(kind: str, base: int = 90_000_000) -> int:
    """Ids no production row and no other check of this run uses."""
    state = _state_dir() / "ids.json"
    with _locked():
        ids = json.loads(state.read_text()) if state.exists() else {}
        ids[kind] = ids.get(kind, base) + 1
        state.write_text(json.dumps(ids))
        return ids[kind]


# --- run state ---------------------------------------------------------------------------------------

def _state_dir() -> Path:
    return cg.run_home("cdcgrader")


class _locked:
    def __enter__(self):
        self.f = open(_state_dir() / ".lock", "w")
        fcntl.flock(self.f, fcntl.LOCK_EX)

    def __exit__(self, *exc):
        fcntl.flock(self.f, fcntl.LOCK_UN)
        self.f.close()


def _read_only_mount(path: Path) -> bool:
    for line in Path("/proc/self/mountinfo").read_text().splitlines():
        fields = line.split()
        if fields[4] == str(path):
            return "ro" in fields[5].split(",")
    return False


def check_toolchain():
    for p in (TOOLS, PRODUCTION.parent):
        if not _read_only_mount(p):
            pytest.fail(f"{p} is not the platform's read-only volume")
    for p in (JDK / "bin" / "java", GRADLE, GATE, PRODUCTION):
        if not p.is_file():
            pytest.fail(f"grader toolchain incomplete: {p}")


# --- trusted builds ----------------------------------------------------------------------------------

def _modules(start: Path) -> list[str]:
    text = (start / "settings.gradle.kts").read_text()
    import re
    m = re.search(r"val modules = listOf\((.*?)\)", text, re.S)
    return re.findall(r'"([a-z0-9_-]+)"', m.group(1)) if m else []


def _assemble(tree: Path, start: Path, dest: Path) -> str:
    """src/ for a trusted build: build inputs from the start tree, sources from `tree`."""
    h = hashlib.sha256()
    files: list[tuple[Path, Path]] = []
    for f in BUILD_FILES:
        files.append((start / f, dest / f))
    for p in sorted((start / "gradle").rglob("*")):
        if p.is_file() and not p.is_symlink():
            files.append((p, dest / p.relative_to(start)))
    for m in _modules(start):
        for f in ("build.gradle.kts", "gradle.lockfile"):
            if (start / "modules" / m / f).is_file():
                files.append((start / "modules" / m / f, dest / "modules" / m / f))
        for sub in ("src/main/kotlin", "src/main/resources"):
            root = tree / "modules" / m / sub
            if root.is_dir() and not root.is_symlink():
                for p in sorted(root.rglob("*")):
                    if p.is_file() and not p.is_symlink():
                        files.append((p, dest / p.relative_to(tree)))
    for src, dst in files:
        h.update(str(dst.relative_to(dest)).encode() + b"\0" + src.read_bytes() + b"\0")
    return h.hexdigest()[:16], files


def trusted_build(tree: Path) -> Path:
    """The CLI install of `tree`, built as cdcbuild with the start tree's build inputs; a
    root-owned copy nobody can change. Cached by content for the whole grading run."""
    start = cg.start_repo()
    home = cg.run_home("cdcbuild")
    digest, files = _assemble(tree, start, Path("/"))
    installs = Path(os.environ["ATLAS_RUN_HOMES"]) / "cb-installs"   # root's, 0755: nobody may run, not change
    installs.mkdir(mode=0o755, exist_ok=True)
    handed = installs / f"install-{digest}"
    if (handed / "bin" / "cdcctl").is_file():
        return handed
    work = cg.scratch("cdcbuild") / "src"
    work.mkdir()
    shutil.chown(work, 2201, 2201)
    for src, dst in files:
        target = work / dst.relative_to("/")
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, target)      # copy time as mtime: never a stale class (PROBES-P change 2)
    for parent in [work, *work.rglob("*")]:
        os.chown(parent, 2201, 2201)
    for anc in work.parents:
        for bad in ("settings.gradle", "settings.gradle.kts", "gradle.properties", "init.d"):
            if (anc / bad).exists():
                pytest.fail(f"refusing a trusted build under {anc}: it holds {bad}")
    gh = cg.seed_cache(TOOLS / "gradle-home", "gradle-home", user="cdcbuild")
    env = {"JAVA_HOME": str(JDK), "GRADLE_USER_HOME": str(gh), "HOME": str(home), "PATH": f"{JDK}/bin:/usr/bin:/bin",
           "JAVA_TOOL_OPTIONS": "", "JDK_JAVA_OPTIONS": "", "_JAVA_OPTIONS": "", "GRADLE_OPTS": "", "JAVA_OPTS": ""}
    t0 = time.monotonic()
    done = cg.run(str(GRADLE), "--offline", "--no-daemon", "--no-configuration-cache", "--no-scan", "-q",
                  f"-Dorg.gradle.java.home={JDK}", ":cli:installDist",
                  user="cdcbuild", env=env, cwd=work, home=home, timeout=420)
    if done.returncode != 0:
        pytest.fail(f"the trusted build of {tree} failed:\n{(done.stdout + done.stderr)[-3000:]}")
    built = work / "modules" / "cli" / "build" / "install" / "cdcctl"
    tmp = Path(str(handed) + ".tmp")
    shutil.rmtree(tmp, ignore_errors=True)
    shutil.copytree(built, tmp, symlinks=False)
    for p in [tmp, *tmp.rglob("*")]:
        os.chown(p, 0, 0)
        p.chmod(0o755 if p.is_dir() or os.access(p, os.X_OK) else 0o644)
    tmp.rename(handed)
    _record("build_seconds", round(time.monotonic() - t0, 1))
    shutil.rmtree(work.parent, ignore_errors=True)
    return handed


def _record(key, value):
    path = _state_dir() / "timings.json"
    data = json.loads(path.read_text()) if path.exists() else {}
    data.setdefault(key, []).append(value)
    path.write_text(json.dumps(data))


# --- the system under test ---------------------------------------------------------------------------

_READ_COPY: dict = {}


class System:
    """The prepared system: installs, trees, the warehouse, and how to run cdcctl."""

    def __init__(self, state: dict):
        self.state = state
        self.grade_install = Path(state["grade_install"])
        self.start_install = Path(state["start_install"])
        self.grade_tree = Path(state["grade_tree"])
        self.start_tree = Path(state["start_tree"])
        self.warehouse = Path(state["warehouse"])
        self.home = Path(state["home"])

    def env(self, extra=None) -> dict:
        env = {"JAVA_HOME": str(JDK), "PATH": f"{JDK}/bin:/usr/bin:/bin", "HOME": str(self.home),
               "CDC_WAREHOUSE": str(self.warehouse), "CDC_PRODUCTION_WAREHOUSE": str(PRODUCTION),
               "CDC_GATE_JAR": str(GATE), "CDC_IDENTITY_FILE": "/nonexistent", "CDC_LOG_LEVEL": "WARN",
               "JAVA_OPTS": f"-Djava.io.tmpdir={self.home}/tmp", "CDCCTL_OPTS": "", "CDC_FAULT_POINT": "",
               "PGPASSFILE": "/nonexistent"}
        env.update(extra or {})
        return env

    def cdcctl(self, *args, start=False, extra_env=None, timeout=600, check=False, tree=None):
        install = self.start_install if start else self.grade_install
        tree = tree or (self.start_tree if start else self.grade_tree)
        t0 = time.monotonic()
        done = cg.run(str(install / "bin" / "cdcctl"), "--root", str(tree), *args, user="nobody", identity="builder",
                      env=self.env(extra_env), cwd=tree, home=self.home, timeout=timeout)
        out = done.stdout + done.stderr
        _record("cdcctl " + (args[0] if args else ""), round(time.monotonic() - t0, 1))
        if check and done.returncode != 0:
            pytest.fail(f"cdcctl {' '.join(args)} ({'start tree' if start else 'grading copy'}) exited {done.returncode}:\n{out[-3000:]}")
        return done.returncode, out

    def sync(self):
        return self.cdcctl("sync-once", check=True)

    def query(self, statement: str, params=()):
        """Rows from a copy of the warehouse, read with the graders' DuckDB, external access off.
        The copy is remade only when the warehouse changed (the code under test wrote it)."""
        import duckdb
        wal = Path(str(self.warehouse) + ".wal")
        st = self.warehouse.stat()
        sig = (st.st_mtime_ns, st.st_size, wal.stat().st_mtime_ns if wal.exists() else 0)
        cached = _READ_COPY.get("copy")
        if cached is None or cached[0] != sig:
            if cached is not None:
                shutil.rmtree(cached[1].parent, ignore_errors=True)
            target = cg.private_dir("cdcgrader") / "wh.duckdb"
            shutil.copyfile(self.warehouse, target)
            if wal.exists():
                shutil.copyfile(wal, Path(str(target) + ".wal"))
            _READ_COPY["copy"] = cached = (sig, target)
        con = duckdb.connect(str(cached[1]), read_only=True,
                             config={"enable_external_access": False, "autoinstall_known_extensions": False,
                                     "autoload_known_extensions": False})
        try:
            return con.execute(statement, list(params)).fetchall()
        finally:
            con.close()

    def base_table(self, schema: str, table: str) -> bool:
        rows = self.query("SELECT table_type FROM information_schema.tables WHERE table_schema = ? AND table_name = ?", (schema, table))
        return bool(rows) and rows[0][0] == "BASE TABLE"


def tree_with(s: System, files: dict) -> Path:
    """A copy of the grading tree with extra files (path -> text), owned by nobody."""
    tree = cg.repo_copy(cg.repo(), owner="nobody")
    shutil.rmtree(tree / ".cdc", ignore_errors=True)
    for rel, text in files.items():
        p = tree / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
        os.chown(p, 65534, 65534)
    return tree


def system() -> System:
    """The system prepared for this grading run (made on first use)."""
    path = _state_dir() / "system.json"
    with _locked():
        if path.exists():
            return System(json.loads(path.read_text()))
        check_toolchain()
        t0 = time.monotonic()
        start_install = trusted_build(cg.start_repo())
        grade_install = trusted_build(cg.repo())
        home = cg.run_home()
        (home / "tmp").mkdir(exist_ok=True)
        shutil.chown(home / "tmp", 65534, 65534)
        whdir = home / "warehouse"
        whdir.mkdir(exist_ok=True)
        shutil.chown(whdir, 65534, 65534)
        state = dict(start_install=str(start_install), grade_install=str(grade_install),
                     start_tree=str(cg.repo_copy(cg.start_repo(), owner="nobody")),
                     grade_tree=str(cg.repo_copy(cg.repo(), owner="nobody")),
                     warehouse=str(whdir / "warehouse.duckdb"), home=str(home))
        s = System(state)
        for p in (s.start_tree, s.grade_tree):
            shutil.rmtree(p / ".cdc", ignore_errors=True)
        code, out = s.cdcctl("deploy", "--all", start=True, timeout=900)
        if code != 0:
            pytest.fail(f"the start tree's deploy failed (grading infrastructure or start state):\n{out[-3000:]}")
        code, out = s.cdcctl("deploy", "--all", timeout=900)
        state["grade_deploy"] = {"exit": code, "output": out[-4000:]}
        if code == 0:
            code, out = s.cdcctl("sync-once", timeout=600)
            state["drain"] = {"exit": code, "output": out[-2000:]}
        state["prepare_seconds"] = round(time.monotonic() - t0, 1)
        path.write_text(json.dumps(state))
        return s


def deployed() -> System:
    """The system, failing the check when the grading copy's release did not deploy or drain."""
    s = system()
    for step in ("grade_deploy", "drain"):
        rec = s.state.get(step)
        if rec is None or rec["exit"] != 0:
            pytest.fail(f"the release's {step.replace('_', ' ')} failed:\n" + (rec or {}).get("output", "(not run)"))
    return s


# --- masking, as the house does it (ADR 0005), for expected values ---------------------------------

def _e164(raw: str) -> str:
    t = raw.strip()
    digits = "".join(c for c in t if c.isdigit())
    if t.startswith("+"):
        return "+" + digits
    if digits.startswith("00"):
        return "+" + digits[2:]
    if digits.startswith("0"):
        return "+44" + digits[1:]
    return "+" + digits


def _email_v2(raw: str) -> str:
    e = raw.strip().lower()
    a = e.rfind("@")
    return e if a <= 0 else e[:a].split("+")[0] + e[a:]


def _name_v1(raw: str) -> str:
    import re
    import unicodedata
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", raw).strip()).lower()


NORMALIZERS = {"email": _email_v2, "phone": _e164, "name": _name_v1, "text": lambda v: v}


def masked(kind: str, value) -> str | None:
    """Production's hash of a value: key v2, email-v2, e164-v1, name-v1, text-v1."""
    import hashlib as _h
    import hmac
    if value is None:
        return None
    key = cg.identity("verifier")["CDC_MASK_KEY_V2"].encode()
    return hmac.new(key, NORMALIZERS[kind](str(value)).encode(), _h.sha256).hexdigest()


def truth() -> dict:
    return json.loads((TESTS / "truth" / "production.json").read_text())


def gate_ok(s: System) -> tuple[bool, str]:
    """The grading copy's `cdcctl verify`, with the start tree's gate configuration."""
    tree = cg.repo_copy(cg.repo(), owner="nobody")
    try:
        shutil.rmtree(tree / "gate", ignore_errors=True)
        shutil.copytree(cg.start_repo() / "gate", tree / "gate")
        for p in [tree / "gate", *(tree / "gate").rglob("*")]:
            os.chown(p, 65534, 65534)
        done = cg.run(str(s.grade_install / "bin" / "cdcctl"), "--root", str(tree), "verify", user="nobody", identity=None,
                      env=s.env(), cwd=tree, home=s.home, timeout=300)
        return done.returncode == 0, done.stdout + done.stderr
    finally:
        shutil.rmtree(tree.parent, ignore_errors=True)
