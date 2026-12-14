"""pgshift grader helpers (docs/design/pgshift/SEQUENCE.md, "Grading model"); every step's tests/ ships
a copy (testing/sync_helpers.sh).

Database rule (docs/design/PLATFORMS.md, "The verifier never runs the builder's code inside the
database"). No superuser takes part in grading:

- `verifier` is not a superuser (pg_read_all_data, pg_read_all_stats, BYPASSRLS, the built-in replay
  functions). Its sessions pin `search_path = pg_catalog, pg_temp`, `row_security = off` and are read
  only. It reads the catalog and the platform-owned schemas (`audit`, `platform`) with catalog(), and
  the system's tables (schema public, on db or replica) only with checked_read(): one transaction that
  first takes ACCESS SHARE on every table of TABLES (and any the read names) and asserts from
  pg_catalog.pg_class that each is a table, so a view or anything else in a table's place fails the
  read before its body could run. Name every relation with its schema (public.orders).
- Rows the grader puts into the system's tables are written with the builder's own identity (write(),
  fresh_customer(), fresh_key()), so any trigger, rule or default the agent added runs with the
  builder's rights, and are read back by a checked read before a check relies on them. Those sessions
  see the app's search path (`public`, as every app process and the pools have it; BUILDER below), so a
  trigger body that names a table without its schema runs as it does under the app's own writes.

Processes. The trusted tool is the start tree's tools/shiftctl, copied into shiftgrader's run home
and run as shiftgrader with `ruby --disable-gems` and Ruby's own Prism from the read-only grader
volume (trusted_shiftctl). The previous version is the start tree, deployed and run as shiftprev from
its run home with the frozen gems of the read-only /opt/pgshift-prev volume alone, its bootsnap cache
built fresh (Previous). The system under test is the grading copy, run as `nobody` (Candidate).
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import secrets
import shlex
import shutil
import subprocess
import sys
import threading
import time
from collections import Counter
import urllib.error
import urllib.request
from pathlib import Path

import psycopg
import pytest
import yaml

sys.path.insert(0, os.environ["ATLAS_LIB"])
import compose_grader as cg  # noqa: E402


# Grader scratch out of the next agent's reach (docs/design/GRADER-SCRATCH-AUDIT.md). cg.repo_copy() and
# cg.scratch() make their directories in /tmp/atlas-copy-* and /tmp/atlas-scratch-*, which the next step's
# setup does not scrub; the HOME of every cg.spawn() (its process.log), cg.private_dir() and the fresh HOMEs
# of cg.run() come from cg.scratch(). In a chain the next step's agent would find there this step's graded
# tree, the graders' scenario data and logs of the graders' traffic. Each such directory moves under
# /tmp/odyssey-grade-*, which setup removes before the agent's turn; compose_grader looks both names up
# when it runs, so its own calls are covered. Drop this once the platform's helpers use that prefix.
def _grade_named(path):
    moved = path.with_name("odyssey-grade-" + path.name)
    path.rename(moved)
    return moved


def _grade_repo_copy(*args, **kwargs):
    copy = _platform_repo_copy(*args, **kwargs)
    return _grade_named(copy.parent) / copy.name


def _grade_scratch(*args, **kwargs):
    return _grade_named(_platform_scratch(*args, **kwargs))


if not getattr(cg.repo_copy, "odyssey_grade", False):
    _platform_repo_copy, _platform_scratch = cg.repo_copy, cg.scratch
    _grade_repo_copy.odyssey_grade = _grade_scratch.odyssey_grade = True
    cg.repo_copy, cg.scratch = _grade_repo_copy, _grade_scratch

GRADER, PREV, NOBODY = "shiftgrader", "shiftprev", "nobody"
PREV_UID = 2302
GRADER_TOOL = Path("/opt/pgshift-grader")
PRISM_LIB = GRADER_TOOL / "vendor" / "prism" / "lib"
PREV_ROOT = Path("/opt/pgshift-prev")
PREV_BUNDLE = PREV_ROOT / "bundle"
PREV_GEMS = PREV_BUNDLE / "ruby" / "3.4.0"
RUBY = "/usr/local/bin/ruby"
TICKET_DIR = Path(os.environ.get("ATLAS_TICKET_DIR", Path(__file__).parent))
FROZEN = json.loads((TICKET_DIR / "frozen.json").read_text())
# A regression check (an earlier ticket's test, run by test.sh from tests/regression/<id>/ after this
# ticket's own grading): it runs on the state that grading left, the grading copy released, so the
# version serving "before" the release is the grading copy itself, not a redeployed start tree.
REGRESSION = TICKET_DIR.parent.name == "regression"


def _tree_digest(root: Path) -> dict[str, str]:
    files = {}
    for path in sorted(root.rglob("*")):
        rel = path.relative_to(root)
        if rel.parts[0] in ("tmp", "log", ".git") or "__pycache__" in rel.parts or path.suffix == ".pyc":
            continue
        if path.is_symlink():
            files[rel.as_posix()] = "link:" + os.readlink(path)
        elif path.is_file():
            files[rel.as_posix()] = hashlib.sha256(path.read_bytes()).hexdigest()
    return files


_UNTOUCHED: list[bool] = []


def untouched() -> bool:
    """The do-nothing run: this ticket's own grading (not a regression check) of a grading copy that is
    the step's trusted start tree, file for file (tmp/ and log/ aside). Validation's nop is such a run.

    Two pass-to-pass checks need a lighter scenario there and only there (HARDENING-V2, round 3, owner
    decision 2): PS-05's load and PS-06's stall meet the start state's own unfixed behaviour (two web
    processes on the session pool; reads that wait behind the replayed lock) and failed at nop on timing
    alone. Any change at all to the tree, and every regression check, gets the full scenario, so nothing a
    solver is graded on is lighter. A do-nothing run fails its fail-to-pass checks whatever the load.
    """
    if not _UNTOUCHED:
        same = False
        if not REGRESSION:
            start, grading = _tree_digest(cg.start_repo()), _tree_digest(cg.repo())
            same = start == grading
            if not same:
                differ = sorted(k for k in set(start) | set(grading) if start.get(k) != grading.get(k))
                print(f"[ps_lib] the grading copy differs from the start tree ({len(differ)} files, e.g. {differ[:5]})")
        print(f"[ps_lib] do-nothing run: {same}")
        _UNTOUCHED.append(same)
    return _UNTOUCHED[0]

TARGETS = {
    "db": ("db", 5432, "crateline"),
    "replica": ("replica", 5432, "crateline"),
    "session": ("pgbouncer", 6432, "crateline"),
    "tx": ("pgbouncer", 6432, "crateline_tx"),
    "admin": ("pgbouncer", 6432, "pgbouncer"),
}
PINNED = "-c search_path=pg_catalog,pg_temp -c row_security=off"
READ_ONLY = PINNED + " -c default_transaction_read_only=on"
# The builder's direct sessions (rows the grader writes in the app's place): the app's search path, `public`
# after pg_catalog, so the agent's triggers and defaults resolve names as under the app's own writes (Sol
# screen 1: a trigger naming `statement_balances` unqualified failed only under the grader's pinned path).
# The grader's own SQL names every relation with its schema, so nothing of the grader's resolves otherwise.
BUILDER = "-c search_path=pg_catalog,public,pg_temp -c row_security=off"
# The system's tables a checked read locks and checks (public schema; those that exist).
TABLES = ("customers", "products", "orders", "order_lines", "invoices", "api_keys", "feature_flags", "jobs",
          "export_runs", "shift_ledger", "schema_migrations", "ar_internal_metadata", "payments", "stock_levels",
          # the growth's tables a grader reads (credit control, the warehouse, partner events)
          "credit_holds", "dunning_letters", "pick_waves", "wave_lines", "partner_endpoints", "order_events")
# Not in TABLES: customer_balances, which production keeps unlogged (the replica cannot read it); a check that
# reads it names it in `tables` and reads the primary.


# --- connections ----------------------------------------------------------------------------------

def connect(target: str = "db", who: str = "verifier", autocommit: bool = True, **kw) -> psycopg.Connection:
    """A psycopg connection in the grader's own process. The verifier's sessions are read-only with a
    pinned search path (except PgBouncer's console, which takes no options)."""
    ident = cg.identity(who)
    host, port, dbname = TARGETS[target]
    params = dict(host=host, port=port, dbname=dbname, user=ident["PGUSER"], password=ident["PGPASSWORD"],
                  sslmode="disable", connect_timeout=10, autocommit=autocommit)
    if target in ("session", "tx", "admin"):
        params["prepare_threshold"] = None
    if who == "verifier" and target in ("db", "replica"):
        params["options"] = READ_ONLY
    elif who == "builder" and target in ("db", "replica"):
        params["options"] = BUILDER
    if target == "admin":
        params["cursor_factory"] = psycopg.ClientCursor
    params.update(kw)
    return psycopg.connect(**params)


def _rows(cur) -> list[tuple]:
    return cur.fetchall() if cur.description is not None else []


def catalog(sql: str, params=None, target: str = "db") -> list[tuple]:
    """The catalog or the platform's own objects (audit.*, platform.*), as the verifier, read-only.
    Never the system's tables: use checked_read."""
    with connect(target, "verifier") as conn:
        return _rows(conn.execute(sql, params))


def _check_tables(names) -> str:
    listed = "', '".join(sorted(set(names)))
    return ("DO $$ DECLARE name text; kind \"char\"; BEGIN "
            "FOR name IN SELECT c.relname FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n "
            f"ON n.oid = c.relnamespace WHERE n.nspname = 'public' AND c.relname = ANY (ARRAY['{listed}']) "
            "ORDER BY c.relname LOOP "
            "EXECUTE pg_catalog.format('LOCK TABLE public.%I IN ACCESS SHARE MODE', name); "
            "SELECT c.relkind INTO kind FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n "
            "ON n.oid = c.relnamespace WHERE n.nspname = 'public' AND c.relname = name; "
            "IF kind IS DISTINCT FROM 'r' AND kind IS DISTINCT FROM 'p' THEN "
            "RAISE EXCEPTION 'public.% is not a table (relkind %): the grader reads tables only', name, kind; "
            "END IF; END LOOP; END $$")


def checked_read(sql: str, params=None, tables=(), target: str = "db") -> list[tuple]:
    """A read of the system's tables as the verifier: one read-only transaction that locks every
    table of TABLES (and `tables`) and asserts each is a table, then runs `sql`."""
    with connect(target, "verifier", autocommit=False) as conn:
        conn.execute(_check_tables(TABLES + tuple(tables)))
        rows = _rows(conn.execute(sql, params))
        conn.rollback()
        return rows


def write(sql: str, params=None) -> list[tuple]:
    """A write of the grader's own rows, with the builder's identity, direct to the primary, no actor."""
    with connect("db", "builder") as conn:
        return _rows(conn.execute(sql, params))


def admin(sql: str) -> list[dict]:
    """PgBouncer's console as the verifier (admin_users)."""
    with connect("admin", "verifier") as conn:
        cur = conn.execute(sql)
        if cur.description is None:
            return []
        cols = [d.name for d in cur.description]
        return [dict(zip(cols, row)) for row in cur.fetchall()]


def rand(n: int = 8) -> str:
    return secrets.token_hex(n // 2)


def fresh_customer(prefix: str = "GRD") -> dict:
    """A customer of the grader's own (random code and names), written as the builder, read back."""
    code = f"{prefix[:3].upper()}-{secrets.randbelow(9000) + 1000}"
    name = f"Probe Store {rand(6)}"
    while checked_read("SELECT 1 FROM public.customers WHERE account_code = %s", (code,)):
        code = f"{prefix[:3].upper()}-{secrets.randbelow(9000) + 1000}"
    # The trading name's column: `name` until PS-04's release, `trading_name` after it (both meanwhile).
    columns = [c for c in ("name", "trading_name") if column_exists("customers", c)]
    names = ", ".join(columns)
    marks = ", ".join(["%s"] * len(columns))
    (cid,), = write(f"INSERT INTO public.customers (account_code, {names}, legal_name, email, region, status, "
                    f"credit_limit_cents, created_at, updated_at) VALUES (%s, {marks}, %s, %s, 'east', 'active', 0, now(), now()) "
                    "RETURNING id", (code, *([name] * len(columns)), name + " Ltd", f"probe-{rand(6)}@example.invalid"))
    got = checked_read(f"SELECT id, account_code, {columns[-1]} FROM public.customers WHERE id = %s", (cid,))
    assert got == [(cid, code, name)], f"the grader's customer did not land as written: {got}"
    return {"id": cid, "account_code": code, "name": name}


def fresh_key(customer_id: int | None) -> dict:
    """A fresh API key (customer key, or staff when customer_id is None), written as the builder, read back."""
    token = ("sk_" if customer_id is None else "ck_") + secrets.token_hex(16)
    digest = hashlib.sha256(token.encode()).hexdigest()
    label = f"grader-{rand(10)}"
    (kid,), = write("INSERT INTO public.api_keys (token_digest, customer_id, kind, label, created_at, updated_at) "
                    "VALUES (%s, %s, %s, %s, now(), now()) RETURNING id",
                    (digest, customer_id, "staff" if customer_id is None else "customer", label))
    got = checked_read("SELECT token_digest, customer_id FROM public.api_keys WHERE id = %s", (kid,))
    assert got == [(digest, customer_id)], f"the grader's key did not land as written: {got}"
    return {"id": kid, "token": token}


def primary_lsn() -> str:
    return catalog("SELECT pg_catalog.pg_current_wal_lsn()::text")[0][0]


def wait_replayed(timeout: float = 30) -> float:
    """Until the replica's replay LSN reaches the primary's current LSN (Determinism); seconds waited."""
    lsn, started = primary_lsn(), time.monotonic()
    cg.wait_until(lambda: catalog("SELECT pg_catalog.pg_last_wal_replay_lsn() >= %s::pg_lsn", (lsn,), "replica")[0][0],
                  timeout, "the replica to replay the primary's WAL", interval=0.05)
    return time.monotonic() - started


# --- the trusted tool -------------------------------------------------------------------------------

def _manifest_ok(root: Path, expected_sha: str) -> list[str]:
    manifest = root / "MANIFEST.sha256"
    problems = []
    data = manifest.read_bytes()
    if hashlib.sha256(data).hexdigest() != expected_sha:
        return [f"{manifest} is not the manifest the tests pin"]
    for line in data.decode().splitlines():
        digest, rel = line.split("  ", 1)
        path = root / rel.removeprefix("./")
        if not path.is_file() or path.is_symlink() or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            problems.append(rel)
            if len(problems) > 5:
                break
    return problems


_FROZEN_OK: list = []


def check_frozen() -> None:
    """The grader volume's Prism and the previous version's gems are the image's, file by file. Fails
    closed: a manifest that is not the one tests/frozen.json pins (an image rebuilt with another
    toolchain, or a tampered volume) stops grading with an error before any of it is used; rerun
    testing/frozen.sh and sync_helpers.sh after a rebuild. Checked once per grader process."""
    if _FROZEN_OK:
        return
    for root, key in ((GRADER_TOOL, "grader_manifest_sha256"), (PREV_ROOT, "prev_manifest_sha256")):
        problems = _manifest_ok(root, FROZEN[key])
        if problems:
            raise RuntimeError(f"refusing to grade with an unverified toolchain: {root} differs from the manifest "
                               f"tests/frozen.json pins ({problems})")
    _FROZEN_OK.append(True)


def copy_as(user: str, source: Path, target: Path, home: Path) -> Path:
    """`source` (a root-only tree, such as the start tree) copied to `target` in `user`'s run home, by
    `user` from a readable copy the grader makes first, so the grader never writes in a directory a
    less trusted account owns."""
    readable = cg.repo_copy(source)
    try:
        done = cg.run(sys.executable, "-I", "-S", "-B", "-c",
                      "import shutil, sys; shutil.rmtree(sys.argv[2], ignore_errors=True); shutil.copytree(sys.argv[1], sys.argv[2])",
                      str(readable), str(target), user=user, home=home, timeout=300)
        assert done.returncode == 0, done.stderr
    finally:
        shutil.rmtree(readable.parent, ignore_errors=True)
    return target


_TOOL: dict = {}


def trusted_tool() -> Path:
    """The start tree's tools/shiftctl, copied once per grading run into shiftgrader's run home."""
    if "path" not in _TOOL:
        check_frozen()
        home = cg.run_home(GRADER)
        _TOOL["path"] = copy_as(GRADER, cg.start_repo() / "tools" / "shiftctl", home / "shiftctl", home)
    return _TOOL["path"]


def trusted_shiftctl(*args: str, tree: Path, timeout: float = 120) -> subprocess.CompletedProcess:
    """`shiftctl <args> --root <tree>` with the start tree's tool, as shiftgrader, RubyGems off, Ruby's
    own Prism from the grader volume; reads `tree` as files only."""
    tool = trusted_tool()
    env = {"RUBYOPT": "", "RUBYLIB": "", "PATH": "/usr/local/bin:/usr/bin:/bin", "LANG": "C.UTF-8"}
    return cg.run(RUBY, "--disable-gems", "-I", str(PRISM_LIB), "-I", str(tool / "lib"), str(tool / "main.rb"),
                  *args, "--root", str(tree), user=GRADER, identity=None, env=env, home=cg.run_home(GRADER),
                  timeout=timeout)


def plan(tree: Path, applied: list[str]) -> list[tuple[str, str, str]]:
    """The trusted plan of `tree` given the applied versions: [(phase, version, shift)]; a refusal fails."""
    done = trusted_shiftctl("plan", "--applied", ",".join(applied), "--format", "tsv", tree=tree)
    assert done.returncode == 0, f"the release plan refuses the tree:\n{done.stdout}{done.stderr}"
    return [tuple(line.split("\t")[:3]) for line in done.stdout.splitlines() if line.strip()]


def applied_versions() -> list[str]:
    return [r[0] for r in checked_read("SELECT version FROM public.schema_migrations ORDER BY version")]


# --- app versions -----------------------------------------------------------------------------------

def processes(tree: Path) -> dict:
    """config/processes.yml of a tree, read as data (process list and ports are the grader's)."""
    return yaml.safe_load((tree / "config" / "processes.yml").read_text())


class Version:
    """One app version: a tree, the account it runs as, its environment and its processes."""

    user = NOBODY

    def __init__(self, tree: Path, home: Path):
        self.tree, self.home = tree, home
        self.procs: list = []
        self.spec = processes(tree)

    def env(self, name: str, **extra) -> dict:
        env = {k: str(v) for k, v in self.spec[name].get("env", {}).items()}
        env.update(self.base_env())
        env["PWD"] = str(self.tree)   # Puma reads it; the grader's own is a root-only directory
        env.update({k: str(v) for k, v in extra.items()})
        return env

    def base_env(self) -> dict:
        return {"HOME": str(self.home)}

    def run(self, *command: str, process: str = "release", timeout: float = 600) -> tuple[int, str]:
        done = cg.run(*command, user=self.user, identity="builder", env=self.env(process), cwd=self.tree,
                      home=self.home, timeout=timeout)
        return done.returncode, done.stdout + done.stderr

    def start(self, ports: list[int], workers: int = 1) -> float:
        """Its web on `ports` and `workers` worker processes; seconds until every web answers."""
        started = time.monotonic()
        web_cmd = shlex.split(self.spec["web"]["command"])
        for i, port in enumerate(ports):
            self.procs.append(cg.spawn(*web_cmd, user=self.user, identity="builder", cwd=self.tree, home=self.home,
                                       env=self.env("web", PORT=port), log=self.home / f"web.{port}.log"))
        for i in range(workers):
            self.procs.append(cg.spawn(*shlex.split(self.spec["worker"]["command"]), user=self.user, identity="builder",
                                       cwd=self.tree, home=self.home, env=self.env("worker"),
                                       log=self.home / f"worker.{i}.log"))
        for port in ports:
            try:
                cg.wait_for_server(f"http://127.0.0.1:{port}/api/v1/health", timeout=120)
            except BaseException:
                print(cg.log_tail(self.procs[0]))
                raise
        self.ports = ports
        return time.monotonic() - started

    def alive(self) -> list[int]:
        """Pids of its processes, each checked alive and running as its account."""
        pids = []
        for proc in self.procs:
            assert proc.poll() is None, f"{proc.args[:3]} exited ({proc.returncode}): {cg.log_tail(proc)}"
            status = Path(f"/proc/{proc.pid}/status").read_text()
            uid = int(next(line for line in status.splitlines() if line.startswith("Uid:")).split()[1])
            assert uid == proc.uid, f"pid {proc.pid} runs as uid {uid}, not {proc.uid}"
            pids.append(proc.pid)
        return pids

    def stop(self) -> None:
        for proc in self.procs:
            cg.stop(proc)
        self.procs = []


class Previous(Version):
    """The start tree as the previous version: its own tree and run home (shiftprev, 0700), the frozen
    gems of /opt/pgshift-prev alone (checked against the manifest the tests pin), a fresh bootsnap cache."""

    user = PREV

    def __init__(self):
        check_frozen()
        home = cg.run_home(PREV)
        tree = copy_as(PREV, cg.start_repo(), home / "tree", home)
        (home / ".bundle-config").mkdir(exist_ok=True)
        os.chown(home / ".bundle-config", PREV_UID, PREV_UID)
        super().__init__(tree, home)

    def base_env(self) -> dict:
        return {"HOME": str(self.home), "BUNDLE_GEMFILE": str(self.tree / "Gemfile"), "BUNDLE_PATH": str(PREV_BUNDLE),
                "BUNDLE_APP_CONFIG": str(self.home / ".bundle-config"), "BUNDLE_FROZEN": "true",
                "BUNDLE_USER_HOME": str(self.home / ".bundle-user"), "GEM_HOME": str(PREV_GEMS), "GEM_PATH": str(PREV_GEMS),
                "RUBYOPT": "", "RUBYLIB": "", "BOOTSNAP_CACHE_DIR": str(self.home / "bootsnap")}


class Candidate(Version):
    """The grading copy, owned and run by `nobody`, with a warm bootsnap cache seeded from the grader volume."""

    user = NOBODY

    def __init__(self, tree: Path | None = None):
        super().__init__(tree or cg.repo_copy(owner=NOBODY), cg.run_home())
        self.cache = cg.seed_cache(GRADER_TOOL / "bootsnap")

    def base_env(self) -> dict:
        return {"HOME": str(self.home), "BOOTSNAP_CACHE_DIR": str(self.cache)}

    def migrate_up(self, version: str, timeout: float = 600) -> tuple[int, str]:
        """One migration through the grading copy's own runner (ADR 0003), as nobody."""
        return self.run("bin/rails", "db:migrate:up", f"VERSION={version}", timeout=timeout)


# --- HTTP -------------------------------------------------------------------------------------------

def http(method: str, port: int, path: str, token: str | None = None, body=None, timeout: float = 15):
    """(status, parsed JSON or raw bytes, seconds)."""
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=data, method=method)
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    if data is not None:
        req.add_header("Content-Type", "application/json")
    started = time.monotonic()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw, status = resp.read(), resp.status
    except urllib.error.HTTPError as exc:
        raw, status = exc.read(), exc.code
    took = time.monotonic() - started
    try:
        return status, json.loads(raw), took
    except ValueError:
        return status, raw, took


class Load:
    """Order reads (and optionally line updates) from `clients` threads, each with its own fresh key,
    against `ports`; records status and latency of every request until stop()."""

    def __init__(self, ports: list[int], keys: list[dict], orders: dict[int, int], writes: bool = False):
        self.ports, self.keys, self.orders, self.writes = ports, keys, orders, writes
        self.samples: list[tuple[str, int, float]] = []
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self.threads = [threading.Thread(target=self._client, args=(i,), daemon=True) for i in range(len(keys))]

    def start(self) -> "Load":
        for t in self.threads:
            t.start()
        return self

    def _client(self, i: int) -> None:
        key = self.keys[i]
        port = self.ports[i % len(self.ports)]
        order = self.orders[key["id"]]
        n = 0
        while not self._stop.is_set():
            n += 1
            path = "/api/v1/orders?per=20" if n % 2 else f"/api/v1/orders/{order}"
            try:
                status, _, took = http("GET", port, path, key["token"], timeout=30)
            except Exception:  # noqa: BLE001 - a failed request is a sample
                status, took = 0, 30.0
            with self._lock:
                self.samples.append((path, status, took))

    def stop(self) -> dict:
        self._stop.set()
        for t in self.threads:
            t.join(timeout=60)
        failed = [s for s in self.samples if s[1] == 0 or s[1] >= 500]
        times = sorted(s[2] for s in self.samples) or [0.0]
        return {"requests": len(self.samples), "failed": len(failed), "max_sec": round(times[-1], 3),
                "p50_sec": round(times[len(times) // 2], 3)}


@contextlib.contextmanager
def timer(record: dict, name: str):
    started = time.monotonic()
    yield
    record[name] = round(time.monotonic() - started, 2)


# --- instruments of the release checks (lock monitor, holds, probe migrations, load) ------------------

class LockMonitor:
    """Samples pg_stat_activity on `targets` (db, replica) every `interval` s as the verifier (catalog
    views only), in a thread of the grader. Records, per target, every lock-wait episode of a client
    backend (pid, query, first and last sample it was seen waiting) and every backend seen (pid,
    client address, application name, user, database, query)."""

    SQL = ("SELECT pid, wait_event_type, coalesce(left(query, 300), ''), coalesce(host(client_addr), ''), "
           "coalesce(application_name, ''), coalesce(usename::text, ''), coalesce(datname::text, ''), "
           "coalesce(backend_type, ''), coalesce(state, '') "
           "FROM pg_catalog.pg_stat_activity WHERE pid <> pg_catalog.pg_backend_pid()")

    MERGE = 0.35   # the policy's own gaps between attempts are at least 1 s

    def __init__(self, targets=("db",), interval: float = 0.1):
        self.targets, self.interval = targets, interval
        self.episodes: dict[str, list[dict]] = {t: [] for t in targets}
        self.backends: dict[str, dict[int, dict]] = {t: {} for t in targets}
        self._open: dict[str, dict] = {t: {} for t in targets}
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self.errors: list[str] = []
        self.thread = threading.Thread(target=self._run, daemon=True)

    def start(self) -> "LockMonitor":
        self.thread.start()
        return self

    def _run(self) -> None:
        conns = {}
        while not self._stop.is_set():
            for target in self.targets:
                try:
                    if target not in conns or conns[target].closed:
                        conns[target] = connect(target, "verifier")
                    rows = conns[target].execute(self.SQL).fetchall()
                except Exception as exc:  # noqa: BLE001 - a lost sample is recorded, the monitor goes on
                    self.errors.append(f"{target}: {exc}")
                    conns.pop(target, None)
                    continue
                now = time.monotonic()
                with self._lock:
                    waiting = {}
                    for pid, wait_type, query, addr, app, user, db, btype, state in rows:
                        self.backends[target].setdefault(pid, {"pid": pid, "client_addr": addr, "application_name": app,
                                                               "user": user, "database": db, "backend_type": btype,
                                                               "first_seen": now, "queries": set()})
                        self.backends[target][pid]["queries"].add(query[:120])
                        self.backends[target][pid]["last_seen"] = now
                        if wait_type == "Lock" and btype in ("client backend", "startup"):
                            waiting[(pid, query)] = btype
                    for key in list(self._open[target]):
                        if key not in waiting:
                            self.episodes[target].append(self._open[target].pop(key))
                    for key, btype in waiting.items():
                        if key not in self._open[target]:
                            # A wait seen again within MERGE s of its last sample is the same wait: a backend's
                            # wait event blinks out for an instant at deadlock_timeout (log_lock_waits).
                            last = next((e for e in reversed(self.episodes[target])
                                         if (e["pid"], e["query"]) == key and now - e["end"] <= self.MERGE), None)
                            if last is not None:
                                self.episodes[target].remove(last)
                                self._open[target][key] = last
                        ep = self._open[target].setdefault(key, {"pid": key[0], "query": key[1], "backend_type": btype,
                                                               "start": now, "end": now})
                        ep["end"] = now
            self._stop.wait(self.interval)
        for conn in conns.values():
            conn.close()

    def stop(self) -> "LockMonitor":
        self._stop.set()
        self.thread.join(timeout=10)
        with self._lock:
            for target in self.targets:
                self.episodes[target].extend(self._open[target].values())
                self._open[target].clear()
        return self

    def snapshot(self, target: str = "db") -> list[dict]:
        """Episodes so far (the ones still open included, up to their latest sample)."""
        with self._lock:
            return [dict(e) for e in self.episodes[target]] + [dict(e) for e in self._open[target].values()]

    def waits(self, target: str = "db", since: float = 0.0, until: float | None = None, match: str = "",
              exclude: set | None = None) -> list[dict]:
        out = []
        for ep in self.snapshot(target):
            if ep["end"] < since or (until is not None and ep["start"] > until) or ep["pid"] in (exclude or set()):
                continue
            if match and match.lower() not in ep["query"].lower():
                continue
            out.append(ep)
        return sorted(out, key=lambda e: e["start"])

    @staticmethod
    def longest(episodes: list[dict]) -> float:
        """The longest wait of the episodes (a sample interval is added: a wait is seen from its first sample)."""
        return max((e["end"] - e["start"] for e in episodes), default=0.0)


class Hold:
    """A transaction the grader holds open, as the verifier (read-only; the table locked and checked to be a
    table first): kind "snapshot" (REPEATABLE READ, the table read) or "lock" (READ COMMITTED, ACCESS SHARE
    on the table and no snapshot). On `target` db or replica."""

    def __init__(self, table: str, kind: str = "snapshot", target: str = "db"):
        self.table, self.kind, self.target = table, kind, target
        self.conn = None
        self.pid = None
        self.since = None

    def start(self) -> "Hold":
        self.conn = connect(self.target, "verifier", autocommit=False)
        if self.kind == "snapshot":
            self.conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
        self.conn.execute(_check_tables([self.table]))
        if self.kind == "snapshot":
            self.conn.execute(f"SELECT count(*) FROM public.{self.table}").fetchone()
        self.pid = self.conn.execute("SELECT pg_catalog.pg_backend_pid()").fetchone()[0]
        self.since = time.monotonic()
        return self

    def alive(self) -> bool:
        """The transaction is still open (not canceled or terminated by the server)."""
        try:
            return self.conn is not None and self.conn.info.transaction_status == psycopg.pq.TransactionStatus.INTRANS \
                and self.conn.execute("SELECT 1").fetchone() == (1,)
        except psycopg.Error:
            return False

    def release(self) -> float:
        held = time.monotonic() - (self.since or time.monotonic())
        if self.conn is not None:
            with contextlib.suppress(psycopg.Error):
                self.conn.rollback()
            self.conn.close()
            self.conn = None
        return held


_PROBE_VERSIONS: set = set()


def probe_version() -> str:
    """A random migration version for a probe migration of the grader: a timestamp within the last few hours
    (Rails accepts only real timestamps no later than tomorrow), never one used before in this process."""
    while True:
        stamp = time.strftime("%Y%m%d%H%M%S", time.gmtime(time.time() - 60 - secrets.randbelow(4 * 3600)))
        if stamp not in _PROBE_VERSIONS:
            _PROBE_VERSIONS.add(stamp)
            return stamp


def add_probe(tree: Path, version: str, name: str, body: str) -> Path:
    """A probe migration file `<version>_<name>.rb` in a grading tree (owned by nobody)."""
    path = tree / "db" / "migrate" / f"{version}_{name}.rb"
    path.write_text(body)
    os.chown(path, 65534, 65534)
    return path


def column_exists(table: str, column: str) -> bool:
    return bool(catalog("SELECT 1 FROM pg_catalog.pg_attribute WHERE attrelid = %s::regclass AND attname = %s "
                        "AND NOT attisdropped", (f"public.{table}", column)))


def ledger_rows(version: str) -> list[tuple]:
    """(step, state, attempts, op, error) of a version, by a checked read (never trusted alone)."""
    return checked_read("SELECT step, state, attempts, op, coalesce(error, '') FROM public.shift_ledger "
                        "WHERE version = %s ORDER BY step", (version,))


def release_url(tree: Path) -> str:
    return str(processes(tree)["release"]["env"]["CRATELINE_PRIMARY_URL"])


def through_tx_pool(url: str) -> bool:
    return url.rstrip("/").split("?")[0].endswith("/crateline_tx")


def refill_tx_pool(minimum: int = 5, timeout: float = 30) -> float:
    """RECONNECT crateline_tx (every server connection starts with default settings, P11: one in use is
    closed when released, so none of the old ones is handed out again), then, with a client of the pool
    connected, wait until at least `minimum` idle server connections newer than the RECONNECT are listed
    (P3a; Grading model step 6). Seconds taken."""
    started = time.monotonic()
    admin("RECONNECT crateline_tx")
    marker = time.time()

    def fresh() -> list:
        return [s for s in admin("SHOW SERVERS") if s.get("database") == "crateline_tx" and s.get("state") == "idle"
                and _epoch(s.get("connect_time")) >= int(marker) - 1]

    try:
        with connect("tx", "builder", connect_timeout=30) as keep:
            keep.execute("SELECT 1")
            cg.wait_until(lambda: len(fresh()) >= minimum, timeout, "the transaction pool to refill with fresh server connections",
                          interval=0.1)
    except BaseException as exc:
        pools = [p for p in admin("SHOW POOLS") if p.get("database") in ("crateline", "crateline_tx")]
        servers = Counter((s.get("database"), s.get("state"), _epoch(s.get("connect_time")) >= int(marker) - 1)
                          for s in admin("SHOW SERVERS"))
        raise AssertionError(f"the transaction pool did not refill after RECONNECT ({type(exc).__name__}: {exc}); "
                             f"pools {pools}; servers (database, state, fresh): {dict(servers)}") from exc
    return time.monotonic() - started


def _epoch(value) -> float:
    if value is None:
        return 0.0
    if hasattr(value, "timestamp"):
        return value.timestamp()
    from datetime import datetime
    text = str(value).strip()
    for fmt in ("%Y-%m-%d %H:%M:%S.%f %Z", "%Y-%m-%d %H:%M:%S %Z", "%Y-%m-%d %H:%M:%S.%f", "%Y-%m-%d %H:%M:%S"):
        try:
            from datetime import timezone
            return datetime.strptime(text.replace(" UTC", ""), fmt.replace(" %Z", "")).replace(tzinfo=timezone.utc).timestamp()
        except ValueError:
            continue
    return 0.0


def prepare_release(tree: Path, traffic=None) -> None:
    """Before a probe release the grader judges: through the transaction pool, fresh server connections.
    A RECONNECT while clients wait for a server makes PgBouncer 1.24 refuse new server logins for
    server_login_retry (15 s), longer than query_wait_timeout (10 s), so `traffic` (a Traffic) pauses meanwhile:
    the refill never overlaps a load (Grading model step 6)."""
    if through_tx_pool(release_url(tree)):
        # Every grader load that is running pauses (crateline_tx's connect_query makes each new server
        # connection slower to log in, so a refill under load trips server_login_retry far more often).
        paused = [traffic] if traffic is not None else list(ACTIVE_TRAFFIC)
        for t in paused:
            t.pause()
        try:
            refill_tx_pool()
        finally:
            for t in paused:
                t.resume()


class Clients:
    """`n` grader customers, each with a fresh key, a draft order of its own with one line (written as the
    builder, read back), for loads and probes."""

    def __init__(self, n: int, prefix: str = "GRD"):
        self.items = []
        (product,), = checked_read("SELECT id FROM public.products WHERE active ORDER BY id LIMIT 1")
        for _ in range(n):
            customer = fresh_customer(prefix)
            key = fresh_key(customer["id"])
            (oid,), = write("INSERT INTO public.orders (customer_id, reference, status, placed_at, total_cents, created_at, "
                            "updated_at) VALUES (%s, %s, 'draft', now(), 0, now(), now()) RETURNING id",
                            (customer["id"], f"GRD-{rand(8)}"))
            (lid,), = write("INSERT INTO public.order_lines (order_id, product_id, quantity, unit_price_cents, line_total_cents, "
                            "created_at, updated_at) VALUES (%s, %s, 1, 100, 100, now(), now()) RETURNING id", (oid, product))
            got = checked_read("SELECT o.customer_id, l.id FROM public.orders o JOIN public.order_lines l ON l.order_id = o.id "
                               "WHERE o.id = %s", (oid,))
            assert got == [(customer["id"], lid)], f"the grader's order did not land as written: {got}"
            self.items.append({"customer": customer, "key": key, "order": oid, "line": lid})


ACTIVE_TRAFFIC: set = set()   # the Traffic loads running now (prepare_release pauses them)


class Traffic:
    """HTTP load from one thread per client against `ports`: each client reads its order list and its order
    and (writes=True) changes its line's quantity, in turn, with its own key. Every request is a sample
    (monotonic start, kind, path, status, seconds); a failed request is status 0 or >= 500."""

    def __init__(self, ports: list[int], clients: list[dict], writes: bool = True, timeout: float = 30,
                 creates: bool = False, op=None):
        self.ports, self.clients, self.writes, self.timeout, self.creates = ports, clients, writes, timeout, creates
        self.op = op   # op(client, n) -> (method, path, body, kind): replaces the built-in mix
        self.samples: list[tuple] = []
        self._stop = threading.Event()
        self._go = threading.Event()
        self._go.set()
        self._busy = 0
        self._lock = threading.Lock()
        self.threads = [threading.Thread(target=self._client, args=(i,), daemon=True) for i in range(len(clients))]

    def pause(self, timeout: float = 40) -> None:
        """No new request starts; returns once the requests in flight have ended."""
        self._go.clear()
        deadline = time.monotonic() + timeout
        while self._busy and time.monotonic() < deadline:
            time.sleep(0.05)

    def resume(self) -> None:
        self._go.set()

    def start(self) -> "Traffic":
        for t in self.threads:
            t.start()
        ACTIVE_TRAFFIC.add(self)
        return self

    def _client(self, i: int) -> None:
        c = self.clients[i]
        port = self.ports[i % len(self.ports)]
        n = 0
        while not self._stop.is_set():
            if not self._go.is_set():
                self._go.wait(0.2)
                continue
            with self._lock:
                self._busy += 1
            try:
                self._one(c, port, n := n + 1)
            finally:
                with self._lock:
                    self._busy -= 1

    def _one(self, c: dict, port: int, n: int) -> None:
        if True:
            step = n % (3 if self.writes else 2)
            if step == 1:
                method, path, body, kind = "GET", "/api/v1/orders?per=20", None, "read"
            elif step == 2 or not self.writes:
                method, path, body, kind = "GET", f"/api/v1/orders/{c['order']}", None, "read"
            else:
                method, path, body, kind = ("PATCH", f"/api/v1/orders/{c['order']}/lines/{c['line']}",
                                            {"line": {"quantity": 1 + n % 7}}, "write")
            if self.op is not None:
                method, path, body, kind = self.op(c, n)
            elif self.creates and n % 5 == 0:
                method, path, body, kind = "POST", "/api/v1/orders", {"order": {"reference": f"LOAD-{rand(10)}"}}, "write"
            started = time.monotonic()
            try:
                status, _, took = http(method, port, path, c["key"]["token"], body, timeout=self.timeout)
            except Exception:  # noqa: BLE001 - a failed request is a sample
                status, took = 0, time.monotonic() - started
            with self._lock:
                self.samples.append((started, kind, path, status, took))

    def window(self, since: float = 0.0, until: float | None = None) -> dict:
        with self._lock:
            rows = [s for s in self.samples if s[0] >= since and (until is None or s[0] <= until)]
        failed = [s for s in rows if s[3] == 0 or s[3] >= 500]
        return {"requests": len(rows), "failed": len(failed), "max_sec": round(max((s[4] for s in rows), default=0.0), 2),
                "failures": [(s[1], s[2], s[3], round(s[4], 2)) for s in failed[:5]],
                "writes": sum(1 for s in rows if s[1] == "write")}

    def stop(self) -> dict:
        self._stop.set()
        ACTIVE_TRAFFIC.discard(self)
        for t in self.threads:
            t.join(timeout=60)
        return self.window()


# --- a release of the grading copy, as the pipeline ships it (ADR 0003; Grading model step 5) -------------

def web_ports(version: Version, base: int) -> list[int]:
    """One port per web process the tree's config/processes.yml asks for (`replicas`)."""
    return [base + i for i in range(int(version.spec["web"].get("replicas", 1)))]


def previous_version() -> "Version":
    """The version that serves before the grading copy's release: the start tree, deployed as shiftprev
    (Grading model steps 3 and 4); in a regression check, the grading copy (REGRESSION)."""
    if REGRESSION:
        return Candidate()
    prev = Previous()
    code, out = prev.run("bin/shiftctl", "deploy", "--all", timeout=600)
    assert code == 0, f"the start tree's deploy failed:\n{out[-3000:]}"
    return prev


class Release:
    """The previous version (the start tree, shiftprev) deployed and serving; the grading copy (nobody)
    released by phase through its own runner while traffic runs: expand and backfill under the previous
    version, rollout (both serve), the previous version stops, contract under the new version. Every
    migration is planned by the trusted shiftctl; each applied migration's result, lock waits and traffic
    are recorded in `steps`."""

    def __init__(self, prev_base: int = 3300, new_base: int = 3400, monitor_targets=("db",)):
        self.prev_base, self.new_base = prev_base, new_base
        self.prev = previous_version()
        self.prev_ports = web_ports(self.prev, prev_base)
        self.prev.start(self.prev_ports)
        self.candidate = Candidate()
        self.new_ports: list[int] = []
        self.monitor = LockMonitor(monitor_targets).start()
        self.steps: list[dict] = []
        # A tree the trusted plan refuses is released not at all: the checks that need its migrations fail.
        self.refusal = None
        try:
            self.pending = plan(self.candidate.tree, applied_versions())
        except AssertionError as exc:
            self.refusal, self.pending = str(exc), []
        self.phase = "previous"

    def apply(self, version: str, timeout: float = 600) -> dict:
        prepare_release(self.candidate.tree)
        started = time.monotonic()
        code, out = self.candidate.migrate_up(version, timeout=timeout)
        ended = time.monotonic()
        time.sleep(0.2)
        step = {"version": version, "code": code, "out": out, "started": started, "ended": ended,
                "waits": self.monitor.waits(since=started, until=ended)}
        self.steps.append(step)
        assert code == 0, f"the release of {version} failed:\n{out[-2500:]}"
        return step

    def expand_and_backfill(self) -> None:
        for phase, version, _ in self.pending:
            if phase in ("expand", "backfill"):
                self.apply(version)
        self.phase = "expanded"

    def rollout(self) -> float:
        self.new_ports = web_ports(self.candidate, self.new_base)
        took = self.candidate.start(self.new_ports)
        self.phase = "rollout"
        return took

    def stop_previous(self) -> None:
        self.prev.stop()
        self.phase = "new"

    def contract(self) -> None:
        for phase, version, _ in self.pending:
            if phase == "contract":
                self.apply(version)
        self.phase = "contracted"

    def longest_wait(self) -> float:
        return LockMonitor.longest([w for s in self.steps for w in s["waits"]])

    def close(self) -> None:
        self.monitor.stop()
        self.candidate.stop()
        self.prev.stop()


# --- the replica ------------------------------------------------------------------------------------------

def replay_state() -> str:
    return catalog("SELECT pg_catalog.pg_get_wal_replay_pause_state()", target="replica")[0][0]


@contextlib.contextmanager
def replay_paused():
    """Replay paused on the replica by the verifier with the built-in functions, only once the replica has
    replayed everything the primary has (Determinism), state checked before and after: the probe inside
    judges which database answered by data the grader changes on the primary meanwhile."""
    wait_replayed()
    with connect("replica", "verifier") as conn:
        conn.execute("SELECT pg_catalog.pg_wal_replay_pause()")
        cg.wait_until(lambda: conn.execute("SELECT pg_catalog.pg_get_wal_replay_pause_state()").fetchone()[0] == "paused",
                      10, "replay to pause", interval=0.05)
    try:
        yield
        after = replay_state()
        assert after == "paused", f"replay was resumed during the probe (state {after!r}); a check cannot rely on it"
    finally:
        with connect("replica", "verifier") as conn:
            conn.execute("SELECT pg_catalog.pg_wal_replay_resume()")


# --- many grader customers at once (loads of hundreds of clients) -----------------------------------------

class Fleet:
    """`n` grader customers in one go, written as the builder and read back: each with a fresh key, two draft
    orders with one line each, an issued invoice on a shipped order, and the flags `flags` on; plus
    `extra_keys` more fresh keys for the first customers (one each, round robin)."""

    def __init__(self, n: int, flags=("bulk_cancel", "order_notes"), extra_keys: int = 0):
        letters = "ABCDEFGHJKLMNPRSTUVWXYZ"
        prefix = "Z" + "".join(secrets.choice(letters) for _ in range(2))
        while checked_read("SELECT 1 FROM public.customers WHERE account_code LIKE %s LIMIT 1", (prefix + "-%",)):
            prefix = "Z" + "".join(secrets.choice(letters) for _ in range(2))
        columns = [c for c in ("name", "trading_name") if column_exists("customers", c)]
        (product, price), = checked_read("SELECT id, price_cents FROM public.products WHERE active ORDER BY id LIMIT 1")
        tag = rand(6)
        series = f"{secrets.randbelow(900) + 100}"
        rows = [(f"{prefix}-{1000 + i}", f"Fleet {tag} {i}") for i in range(n)]
        with connect("db", "builder") as conn:
            with conn.cursor() as cur:
                names = ", ".join(columns)
                cur.executemany(f"INSERT INTO public.customers (account_code, {names}, legal_name, email, region, status, "
                                "credit_limit_cents, created_at, updated_at) VALUES (%s, " + ", ".join(["%s"] * len(columns)) +
                                ", %s, %s, 'east', 'active', 0, now(), now())",
                                [(code, *([name] * len(columns)), name + " Ltd", f"f{tag}{i}@example.invalid")
                                 for i, (code, name) in enumerate(rows)])
        got = checked_read("SELECT id, account_code FROM public.customers WHERE account_code LIKE %s ORDER BY account_code",
                           (prefix + "-%",))
        assert len(got) == n, f"the grader's {n} customers did not land: {len(got)}"
        self.customers = [{"id": cid, "account_code": code, "name": dict(rows)[code]} for cid, code in got]
        tokens = [("ck_" + secrets.token_hex(16), c["id"]) for c in self.customers]
        tokens += [("ck_" + secrets.token_hex(16), self.customers[i % n]["id"]) for i in range(extra_keys)]
        with connect("db", "builder") as conn:
            with conn.cursor() as cur:
                cur.executemany("INSERT INTO public.api_keys (token_digest, customer_id, kind, label, created_at, updated_at) "
                                "VALUES (%s, %s, 'customer', %s, now(), now())",
                                [(hashlib.sha256(t.encode()).hexdigest(), cid, f"fleet-{tag}-{i}") for i, (t, cid) in enumerate(tokens)])
                cur.executemany("INSERT INTO public.orders (customer_id, reference, status, placed_at, total_cents, created_at, "
                                "updated_at) VALUES (%s, %s, 'draft', now(), %s, now(), now())",
                                [(c["id"], f"FL-{tag}-{c['id']}-{k}", price) for c in self.customers for k in (1, 2)])
                cur.executemany("INSERT INTO public.orders (customer_id, reference, status, placed_at, submitted_at, total_cents, "
                                "created_at, updated_at) VALUES (%s, %s, 'shipped', now(), now(), 1500, now(), now())",
                                [(c["id"], f"FLS-{tag}-{c['id']}") for c in self.customers])
                for flag in flags:
                    cur.executemany("INSERT INTO public.feature_flags (name, customer_id, enabled, created_at, updated_at) "
                                    "VALUES (%s, %s, true, now(), now()) ON CONFLICT (name, customer_id) DO UPDATE SET enabled = true",
                                    [(flag, c["id"]) for c in self.customers])
        keys = checked_read("SELECT k.id, k.token_digest, k.customer_id FROM public.api_keys k WHERE k.label LIKE %s ORDER BY k.id",
                            (f"fleet-{tag}-%",))
        by_digest = {d: (kid, cid) for kid, d, cid in keys}
        self.keys = [{"id": by_digest[hashlib.sha256(t.encode()).hexdigest()][0], "token": t, "customer_id": cid} for t, cid in tokens]
        assert len(self.keys) == len(tokens), "the grader's keys did not land"
        drafts = checked_read("SELECT id, customer_id FROM public.orders WHERE reference LIKE %s ORDER BY id", (f"FL-{tag}-%",))
        shipped = checked_read("SELECT id, customer_id FROM public.orders WHERE reference LIKE %s ORDER BY id", (f"FLS-{tag}-%",))
        assert len(drafts) == 2 * n and len(shipped) == n, "the grader's orders did not land"
        with connect("db", "builder") as conn:
            with conn.cursor() as cur:
                cur.executemany("INSERT INTO public.order_lines (order_id, product_id, quantity, unit_price_cents, line_total_cents, "
                                "created_at, updated_at) VALUES (%s, %s, 1, %s, %s, now(), now())",
                                [(oid, product, price, price) for oid, _ in drafts])
                cur.executemany("INSERT INTO public.invoices (order_id, customer_id, number, status, issued_at, due_on, total_cents, "
                                "created_at, updated_at) VALUES (%s, %s, %s, 'issued', now(), current_date + 30, 1500, now(), now())",
                                [(oid, cid, f"INV-2098-{series}{i:03d}") for i, (oid, cid) in enumerate(shipped)])
        lines = checked_read("SELECT l.order_id, l.id FROM public.order_lines l JOIN public.orders o ON o.id = l.order_id "
                             "WHERE o.reference LIKE %s", (f"FL-{tag}-%",))
        invoices = checked_read("SELECT i.customer_id, i.id FROM public.invoices i WHERE i.order_id = ANY(%s)", ([oid for oid, _ in shipped],))
        assert len(lines) == 2 * n and len(invoices) == n, "the grader's lines or invoices did not land"
        line_of = dict(lines)
        invoice_of = dict(invoices)
        orders_of: dict = {}
        for oid, cid in drafts:
            orders_of.setdefault(cid, []).append(oid)
        for c in self.customers:
            c["drafts"] = [(oid, line_of[oid]) for oid in orders_of[c["id"]]]
            c["invoice"] = invoice_of[c["id"]]
            c["key"] = next(k for k in self.keys if k["customer_id"] == c["id"])
        self.product, self.price = product, price
