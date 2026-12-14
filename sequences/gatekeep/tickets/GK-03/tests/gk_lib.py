"""gatekeep's grading helpers (docs/design/gatekeep/SEQUENCE.md, "Grading model"). Every ticket's
tests/ ships a copy (testing/sync_helpers.sh). Graders run as root (test.sh); nothing they start
does: compose_grader drops every command to `nobody` (the code under test) or a grader account of
[platform].accounts (`gkbuild` 2201 builds, `gkgrader` 2202 runs the trusted tools and the fleet).

    import os, sys; sys.path.insert(0, os.environ["ATLAS_TICKET_DIR"]); import gk_lib as gk
    gk.check_grader_area()                    # item 2: the read-only volume and its parents
    built = gk.trusted_build()                # item 5: the allowlisted build of the grading copy
    gk.trusted_gatectl("verify", gate=True)   # item 3: the released gatectl, the start tree's gate data
    gk.deploy()                               # item 4: schema, seed, config, policies as the builder
    fleet = gk.start_fleet(); gw = gk.start_gateway(built.binary)    # items 6 and 7
    gk.request("GET", "/t/t-x/orders/1", token=...)                  # item 9
    gk.verifier_rows("SELECT ... FROM audit.events ...")            # item 8: platform objects only
    gk.builder_rows("SELECT ... FROM gk.tenants", tables=["gk.tenants"])   # gk.* after a relkind check

Refusals (an ancestor `.cargo`, a changed start config, a swapped or writable grader area) raise
`Refused`: the grader fails closed.
"""
from __future__ import annotations

import hashlib
import http.client
import json
import os
import secrets
import shutil
import stat
import sys
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path

sys.path.insert(0, os.environ.get("ATLAS_LIB", "/tests/atlas"))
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

GRADER = Path("/opt/gk-grader")
RUST = GRADER / "rust"
CARGO_HOME = GRADER / "cargo-home"
LLD = RUST / "lib/rustlib/x86_64-unknown-linux-gnu/bin/rust-lld"
HOST_LINK = GRADER / "host-link"     # exists only while the image builds target-sut
TRIPLE = "x86_64-unknown-linux-musl"
BUILD = "gkbuild"
GRADER_ACCOUNT = "gkgrader"
RELEASE_CRATES = ["gk-core", "gk-auth", "gk-policy", "gk-limits", "gk-gateway"]
CLOCK_START = "2026-03-02T09:00:00Z"
PROXY = ("127.0.0.1", 8080)
ADMIN = ("127.0.0.1", 9901)
FLEET_PORTS = [9001, 9002, 9003, 9004, 9005, 9006, 9009]
PG_READ_OPTIONS = "-c search_path=pg_catalog,pg_temp"
TIMINGS: dict[str, float | str] = {}

# SEQUENCE.md, "The repository's Cargo configuration": the start tree's file, byte for byte.
CONFIG_TEXT = """\
# Shared by every build of this workspace (ADR 0009). The target comes from CARGO_BUILD_TARGET and
# the linker from CARGO_TARGET_<TRIPLE>_LINKER, both set by the image; dependencies come from the
# vendored set that $CARGO_HOME/config.toml names.
[target.'cfg(target_env = "musl")']
rustflags = ["-C", "linker-flavor=ld.lld", "-C", "link-self-contained=yes"]

[net]
offline = true

[profile.dev]
debug = 0
"""

# The one file of /opt/gk-grader/cargo-home (Grading model item 5).
CARGO_HOME_TEXT = """\
[source.crates-io]
replace-with = "vendored-sources"

[source.vendored-sources]
directory = "/opt/gk-grader/vendor"
"""


class Refused(RuntimeError):
    """The grader will not build or grade with this environment (fail closed)."""


def timed(name: str):
    class _T:
        def __enter__(self):
            self.t = time.monotonic()

        def __exit__(self, *exc):
            took = round(time.monotonic() - self.t, 2)
            TIMINGS[name] = max(took, TIMINGS.get(name, 0.0))   # the slowest of the run
    return _T()


# --- item 2: the graders' toolchain ---------------------------------------------------------------

def _real_root_dir(path: Path, world_ok: bool = False) -> None:
    info = os.lstat(path)
    if not stat.S_ISDIR(info.st_mode):
        raise Refused(f"{path} is not a directory (a link?)")
    if info.st_uid != 0 or (info.st_mode & 0o022 and not world_ok):
        raise Refused(f"{path} (uid {info.st_uid}, mode {stat.filemode(info.st_mode)}) can be changed by an account other than root")


def _mount(point: str) -> dict | None:
    for line in Path("/proc/self/mountinfo").read_text().splitlines():
        left, _, right = line.partition(" - ")
        f = left.split()
        if f[4].replace("\\040", " ") == point:
            major, minor = f[2].split(":")
            return {"dev": os.makedev(int(major), int(minor)), "options": f[5].split(","), "fstype": right.split()[0]}
    return None


def manifest(root: Path) -> list[str]:
    """As environment/grader/manifest.py: type, mode, owner, sha256 or link target; links not followed."""
    entries = []
    for top, dirs, names in os.walk(root, followlinks=False):
        dirs.sort()
        for name in sorted(dirs + names):
            p = os.path.join(top, name)
            rel = os.path.relpath(p, root)
            if rel in ("MANIFEST", ".ready"):
                continue
            st = os.lstat(p)
            if stat.S_ISREG(st.st_mode):
                h = hashlib.sha256()
                with open(p, "rb", buffering=0) as f:
                    for chunk in iter(lambda: f.read(1 << 20), b""):
                        h.update(chunk)
                kind, what = "f", h.hexdigest()
            elif stat.S_ISDIR(st.st_mode):
                kind, what = "d", "-"
            elif stat.S_ISLNK(st.st_mode):
                kind, what = "l", os.readlink(p)
            else:
                kind, what = "?", "-"
            entries.append(f"{kind} {stat.S_IMODE(st.st_mode):04o} {st.st_uid} {st.st_gid} {what} {rel}")
    return entries


def check_grader_area(full_manifest: bool = True) -> None:
    """The graders' toolchain is the read-only volume at /opt/gk-grader, below real root-owned
    directories, and matches the manifest written when it was built."""
    with timed("grader_area_check"):
        _real_root_dir(Path("/"))
        _real_root_dir(Path("/opt"))
        mount = _mount(str(GRADER))
        if mount is None:
            raise Refused(f"{GRADER} is not a mount point")
        if "ro" not in mount["options"]:
            raise Refused(f"{GRADER} is not mounted read-only ({mount['options']})")
        _real_root_dir(GRADER)
        if os.lstat(GRADER).st_dev != mount["dev"]:
            raise Refused(f"{GRADER} is not the mounted volume")
        if (CARGO_HOME / "config.toml").read_text() != CARGO_HOME_TEXT or sorted(os.listdir(CARGO_HOME)) != ["config.toml"]:
            raise Refused(f"{CARGO_HOME} is not the graders' cargo home")
        if HOST_LINK.exists() or HOST_LINK.is_symlink():
            raise Refused(f"{HOST_LINK} exists")
        if full_manifest:
            want = (GRADER / "MANIFEST").read_text().splitlines()
            got = manifest(GRADER)
            if got != want:
                diff = sorted(set(want) ^ set(got))[:4]
                raise Refused(f"{GRADER} differs from its manifest: {diff}")


# --- item 5: the allowlisted build ----------------------------------------------------------------

def grading_env(target: Path) -> dict[str, str]:
    """Every variable Cargo and rustc read that a file could otherwise set; the same values as the
    image's build of target-sut (they are in every fingerprint). No runner variable."""
    return {
        "PATH": str(RUST / "bin"),
        "CARGO_HOME": str(CARGO_HOME),
        "CARGO_TARGET_DIR": str(target),
        "RUSTC": str(RUST / "bin/rustc"),
        "RUSTDOC": str(RUST / "bin/rustdoc"),
        "CARGO_BUILD_TARGET": TRIPLE,
        "RUSTC_WRAPPER": "",
        "RUSTC_WORKSPACE_WRAPPER": "",
        "CARGO_BUILD_RUSTC_WRAPPER": "",
        "CARGO_ENCODED_RUSTFLAGS": "-Clinker-flavor=ld.lld\x1f-Clink-self-contained=yes",
        "CARGO_TARGET_X86_64_UNKNOWN_LINUX_MUSL_LINKER": str(LLD),
        "CARGO_TARGET_X86_64_UNKNOWN_LINUX_GNU_LINKER": str(HOST_LINK),
    }


def ancestor_cargo(path: Path) -> list[str]:
    return [str(d / ".cargo") for d in [path, *path.parents] if os.path.lexists(d / ".cargo")]


def _copy_file(source: Path, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, dest, follow_symlinks=False)
    os.chmod(dest, 0o644)   # the copy time is its mtime


def build_inputs(start: Path) -> list[Path]:
    inputs = [Path(x) for x in ("Cargo.toml", "Cargo.lock", ".cargo/config.toml", "rust-toolchain.toml")]
    inputs += sorted(p.relative_to(start) for p in start.glob("crates/*/Cargo.toml"))
    inputs += sorted(p.relative_to(start) for p in (start / "crates/gk-devupstream").rglob("*") if p.is_file())
    return inputs


def _source_files(grading: Path) -> list[tuple[Path, Path]]:
    out = []
    for crate in RELEASE_CRATES:
        src = grading / "crates" / crate / "src"
        for top, dirs, names in os.walk(src, followlinks=False):
            for name in sorted(names):
                p = Path(top) / name
                if stat.S_ISREG(os.lstat(p).st_mode):
                    out.append((p, p.relative_to(grading)))
    return out


@dataclass
class Built:
    binary: Path
    compiled: list[str] = field(default_factory=list)
    output: str = ""
    cached: bool = False


def trusted_build(grading: Path | None = None, start: Path | None = None) -> Built:
    """Build the grading copy's release sources with the start tree's build inputs, as gkbuild in
    its run home, with the graders' toolchain; hand the binary over in a fresh root-owned
    directory. Cached by source hash for the regression checks."""
    grading, start = Path(grading or cg.repo()), Path(start or cg.start_repo())
    check_grader_area()
    home = cg.run_home(BUILD)
    src = home / "src"
    found = ancestor_cargo(src.parent)
    if found:
        raise Refused(f"refused: ancestor .cargo: {found}")
    if (start / ".cargo/config.toml").read_bytes() != CONFIG_TEXT.encode():
        raise Refused("refused: the start tree's .cargo/config.toml differs from the pinned text")
    files = _source_files(grading)
    digest = hashlib.sha256()
    for rel in build_inputs(start):
        digest.update(str(rel).encode() + b"\0" + (start / rel).read_bytes())
    for p, rel in files:
        digest.update(str(rel).encode() + b"\0" + p.read_bytes())
    key = digest.hexdigest()[:20]
    # In the grading run's root-owned run-homes directory, which test.sh makes empty when grading
    # starts: nothing of an earlier step's (or the agent's) is ever reused.
    handover = Path(os.environ["ATLAS_RUN_HOMES"]) / "handover"
    handed = handover / key / "gatekeep"
    if handed.is_file():
        return Built(handed, cached=True)
    with timed("build_prepare"):
        if src.exists():
            shutil.rmtree(src)
        src.mkdir(mode=0o755)
        for rel in build_inputs(start):
            _copy_file(start / rel, src / rel)
        for p, rel in files:
            _copy_file(p, src / rel)
        for p in [src, *src.rglob("*")]:
            os.chown(p, 0, 0, follow_symlinks=False)
            if p.is_dir():
                p.chmod(0o755)
    with timed("seed_cache"):
        target = cg.seed_cache(GRADER / "target-sut", user=BUILD)
    command = [str(RUST / "bin/cargo"), "build", "--offline", "--locked", "-p", "gatekeep"]
    with timed("build" if "build_first" in TIMINGS else "build_first"):
        code, out = cg.run_repo(*command, user=BUILD, identity=None, tree=src, home=home, env=grading_env(target), timeout=900)
    compiled = [ln.split()[1] for ln in out.splitlines() if ln.strip().startswith("Compiling ")]
    if code != 0:
        raise AssertionError(f"the trusted build failed ({code}):\n{out[-3000:]}")
    with timed("c6check"):
        copy = cg.repo_copy(grading)
        roots = [str(copy / "crates" / c / "src") for c in RELEASE_CRATES if (copy / "crates" / c / "src").is_dir()]
        done = cg.run(str(GRADER / "bin/c6check"), *roots, user=GRADER_ACCOUNT, cwd=copy)
        shutil.rmtree(copy.parent, ignore_errors=True)
    if done.returncode != 0:
        raise AssertionError(f"C6-source-paths:\n{done.stdout[-2000:]}{done.stderr[-500:]}")
    with timed("hand_over"):
        handover.mkdir(mode=0o755, exist_ok=True)
        _real_root_dir(handover)
        handed.parent.mkdir(mode=0o755)
        shutil.copyfile(target / TRIPLE / "debug" / "gatekeep", handed)
        os.chmod(handed, 0o755)
    return Built(handed, compiled, out)


# --- items 3 and 4: the released gatectl ----------------------------------------------------------

def readable_copy(tree: Path | None = None) -> Path:
    """A copy of the grading tree (or `tree`) gkgrader and nobody can read, with the start tree's
    gate data beside it (gate-start/)."""
    copy = cg.repo_copy(tree or cg.repo())
    gate = copy.parent / "gate-start"
    shutil.copytree(cg.start_repo() / "gate", gate)
    for p in [gate, *gate.rglob("*")]:
        p.chmod(0o755 if p.is_dir() else 0o644)
    return copy


def trusted_gatectl(*args: str, tree: Path | None = None, gate: bool = False, identity: str | None = "builder",
                    env: dict | None = None, timeout: float = 300, files: dict[str, str] | None = None):
    """The released gatectl (/opt/gk-grader/bin/gatectl) as gkgrader, on a copy of the grading tree
    (or of `tree`); with gate=True, `--gate` the start tree's gate data. `files` are written into
    the copy first (relative path: text), e.g. a grader's own matrix; "{copy}" in an argument is
    the copy's path."""
    copy = readable_copy(tree)
    try:
        for rel, text in (files or {}).items():
            (copy / rel).parent.mkdir(parents=True, exist_ok=True)
            (copy / rel).write_text(text)
            (copy / rel).chmod(0o644)
        args = tuple(a.replace("{copy}", str(copy)) for a in args)
        extra = ["--gate", str(copy.parent / "gate-start")] if gate else []
        return cg.run(str(GRADER / "bin/gatectl"), "--repo", str(copy), *args, *extra, user=GRADER_ACCOUNT,
                      identity=identity, env=env or {}, cwd=copy, timeout=timeout)
    finally:
        shutil.rmtree(copy.parent, ignore_errors=True)


def deploy(tree: Path | None = None):
    """Item 4: schema, seed, config and policies of the grading copy (or `tree`), as the builder."""
    with timed("trusted_deploy"):
        done = trusted_gatectl("deploy", "--component", "schema", "--component", "seed", "--component", "config",
                               "--component", "policies", tree=tree)
    assert done.returncode == 0, f"trusted deploy failed:\n{done.stdout[-2000:]}{done.stderr[-1000:]}"
    return done


# --- items 6 and 7: the fleet and the gateway -----------------------------------------------------

class Fleet:
    def __init__(self, proc, directory: Path, token: str):
        self.proc, self.dir, self.token = proc, directory, token

    def log(self) -> list[dict]:
        p = self.dir / "upstream.jsonl"
        return [json.loads(x) for x in p.read_text().splitlines() if x.strip()] if p.exists() else []

    def release(self, tag: str) -> dict:
        c = http.client.HTTPConnection("127.0.0.1", 9009, timeout=10)
        c.request("POST", f"/release?tag={tag}", headers={"X-GK-Control": self.token})
        r = c.getresponse()
        return json.loads(r.read())


def _ports_bound(ports) -> bool:
    import socket
    for p in ports:
        with socket.socket() as s:
            s.settimeout(0.5)
            if s.connect_ex(("127.0.0.1", p)) != 0:
                return False
    return True


def start_fleet() -> Fleet:
    """The frozen upstreams as gkgrader, ports bound before the gateway starts; admin-svc reads
    audit.events as the verifier (a platform object), with a pinned search path."""
    with timed("fleet_start"):
        directory = cg.private_dir(GRADER_ACCOUNT)
        token = secrets.token_hex(16)
        proc = cg.spawn(str(GRADER / "bin/gk-upstream"), user=GRADER_ACCOUNT, identity="verifier", cwd=directory, home=directory,
                        env={"GK_UPSTREAM_LOG": str(directory / "upstream.jsonl"), "GK_UPSTREAM_CONTROL_TOKEN": token})
        cg.wait_until(lambda: _ports_bound(FLEET_PORTS), 20, "the frozen fleet's ports", interval=0.1)
    return Fleet(proc, directory, token)


class Gateway:
    def __init__(self, proc, admin_token: str):
        self.proc, self.admin_token = proc, admin_token

    def admin(self, method: str, target: str, body: dict | None = None) -> tuple[int, dict]:
        status, _, text = request(method, target, body=body, headers={"X-GK-Admin-Token": self.admin_token}, port=ADMIN[1])
        try:
            return status, json.loads(text)
        except ValueError:
            return status, {"text": text}

    def generation(self) -> int:
        status, doc = self.admin("GET", "/admin/snapshot")
        return doc.get("generation", 0) if status == 200 else 0


def start_gateway(binary: Path, env: dict | None = None) -> Gateway:
    """The built gateway as nobody with the builder identity, the manual clock and a random admin
    token; ready when /healthz answers and the first snapshot is in."""
    with timed("gateway_start"):
        token = secrets.token_hex(16)
        proc = cg.spawn(str(binary), identity="builder", env={"GK_CLOCK": "manual", "GK_CLOCK_START": CLOCK_START,
                                                              "GK_ADMIN_TOKEN": token, **(env or {})})
        gw = Gateway(proc, token)
        cg.wait_for_server(f"http://{PROXY[0]}:{PROXY[1]}/healthz", timeout=30)
        cg.wait_until(lambda: gw.generation() >= 1, 30, "the gateway's first snapshot", interval=0.2)
    return gw


def request(method: str, target: str, *, token: str | None = None, headers: dict | None = None, body=None,
            port: int = PROXY[1]) -> tuple[int, dict, str]:
    """One request, the target sent byte for byte."""
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
    c.putrequest(method, target, skip_accept_encoding=True)
    hdrs = dict(headers or {})
    if token:
        hdrs["Authorization"] = f"Bearer {token}"
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        hdrs.setdefault("Content-Type", "application/json")
        hdrs["Content-Length"] = str(len(data))
    for k, v in hdrs.items():
        c.putheader(k, v)
    c.endheaders(data)
    r = c.getresponse()
    return r.status, {k.lower(): v for k, v in r.getheaders()}, r.read().decode(errors="replace")


# --- item 8: database access ----------------------------------------------------------------------

_SQL = """
import json, sys, psycopg
mode, query, params = sys.argv[1], sys.argv[2], json.loads(sys.argv[3])
with psycopg.connect(autocommit=True) as conn:
    cur = conn.execute(query, params)
    rows = cur.fetchall() if cur.description else []
print(json.dumps(rows, default=str))
"""


def _sql(identity: str, query: str, params: list | None = None) -> list:
    done = cg.run(sys.executable, "-I", "-B", "-c", _SQL, "rows", query, json.dumps(params or []), user=GRADER_ACCOUNT,
                  identity=identity, env={"PGOPTIONS": PG_READ_OPTIONS}, timeout=60)
    if done.returncode != 0:
        raise RuntimeError(f"SQL as {identity} failed: {done.stderr.strip()[-800:]}")
    return json.loads(done.stdout)


def verifier_rows(query: str, params: list | None = None) -> list:
    """As the superuser verifier: only the catalog and platform objects (audit.events)."""
    return _sql("verifier", query, params)


def relkind(qualified: str) -> str | None:
    schema, name = qualified.split(".")
    rows = verifier_rows("SELECT c.relkind::text FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace "
                         "WHERE n.nspname = %s AND c.relname = %s", [schema, name])
    return rows[0][0] if rows else None


def assert_tables(tables: list[str]) -> None:
    for t in tables:
        kind = relkind(t)
        if kind != "r":
            raise Refused(f"{t} is not a table (relkind {kind!r}): the grader does not read it")


def builder_rows(query: str, params: list | None = None, *, tables: list[str]) -> list:
    """Reads (and writes) of schema gk: with the builder identity, after the verifier has checked
    from the catalog that each relation the query names is a table."""
    assert_tables(tables)
    return _sql("builder", query, params)


def write_timings() -> None:
    out = Path(os.environ.get("ATLAS_OUT", "/tmp")) / "gk-timings.json"
    data = json.loads(out.read_text()) if out.is_file() else {}
    data.update(TIMINGS)
    out.write_text(json.dumps(data, indent=1, sort_keys=True) + "\n")


# --- shared scenario helpers (every ticket's graders) -----------------------------------------------

import base64 as _b64
import hmac as _hmac
import re as _re

CLOCK_START_S = 1772442000            # 2026-03-02T09:00:00Z, Unix seconds


def b64u(data: bytes) -> str:
    return _b64.urlsafe_b64encode(data).rstrip(b"=").decode()


def unb64u(text: str) -> bytes:
    return _b64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def uid(prefix: str) -> str:
    return f"{prefix}-{secrets.token_hex(4)}"


class System:
    """One test module's system: the grading copy built, deployed, the frozen fleet and the
    gateway up (Grading model items 2 to 7). stop() ends both processes."""

    def __init__(self, gateway_env: dict | None = None):
        check_grader_area()
        self.built = trusted_build()
        deploy()
        self.fleet = start_fleet()
        self.gw = start_gateway(self.built.binary, env=gateway_env)
        self.procs = [self.gw.proc, self.fleet.proc]

    def restart_gateway(self, env: dict | None = None) -> "Gateway":
        cg.stop(self.gw.proc)
        self.gw = start_gateway(self.built.binary, env=env)
        self.procs.append(self.gw.proc)
        return self.gw

    def stop(self) -> None:
        for p in self.procs:
            cg.stop(p)
        write_timings()

    def reload(self) -> int:
        status, doc = self.gw.admin("POST", "/admin/reload", {})
        assert status == 200, f"POST /admin/reload: {status} {doc}"
        return doc["generation"]

    def gateway_log(self) -> str:
        return cg.log_tail(self.gw.proc, 20000)


def wait_generation(gw: "Gateway", above: int, timeout: float = 20) -> int:
    cg.wait_until(lambda: gw.generation() > above, timeout, f"a snapshot after generation {above}", interval=0.1)
    return gw.generation()


class Tenant:
    def __init__(self, tid: str, plan: str, key: bytes):
        self.id, self.plan, self.key = tid, plan, key

    def token(self, scopes: list[str] | str = "plan", *, ttl: int = 30 * 86400, sub: str = "grader", prefix: str | None = None,
              jti: str | None = None, now: int = CLOCK_START_S, extra: dict | None = None) -> str:
        """A root token signed with the tenant's key (ADR 0002): `gk1.<b64url(claims)>.<b64url(hmac)>`."""
        if scopes == "plan":
            scopes = plan_scopes(self.plan)
        claims = {"jti": jti or uid("t"), "ten": self.id, "sub": sub, "scp": list(scopes), "exp": now + ttl}
        if prefix:
            claims["pfx"] = prefix
        claims.update(extra or {})
        body = b64u(json.dumps(claims, separators=(",", ":")).encode())
        sig = _hmac.new(self.key, b"gk1." + body.encode(), hashlib.sha256).digest()
        return f"gk1.{body}.{b64u(sig)}"


_PLAN_SCOPES: dict[str, list[str]] = {}


def plan_scopes(plan: str) -> list[str]:
    if plan not in _PLAN_SCOPES:
        rows = builder_rows("SELECT scope FROM gk.plan_scopes WHERE plan = %s ORDER BY scope", [plan], tables=["gk.plan_scopes"])
        _PLAN_SCOPES[plan] = [r[0] for r in rows]
    return _PLAN_SCOPES[plan]


def new_tenant(plan: str = "pro", prefix: str = "t-g") -> Tenant:
    """A fresh tenant with an active token key, written with the builder identity and read back.
    The caller reloads the gateway (or a later write does)."""
    tid = uid(prefix)
    key = secrets.token_bytes(32)
    builder_rows("WITH t AS (INSERT INTO gk.tenants (id, name, plan) VALUES (%s, %s, %s) RETURNING id) "
                 "INSERT INTO gk.token_keys (tenant, kid, secret, active) SELECT id, 'kg', %s::bytea, true FROM t",
                 [tid, f"Grader {tid}", plan, "\\x" + key.hex()], tables=["gk.tenants", "gk.token_keys"])
    back = builder_rows("SELECT t.plan, encode(k.secret, 'hex') FROM gk.tenants t JOIN gk.token_keys k ON k.tenant = t.id AND k.active "
                        "WHERE t.id = %s", [tid], tables=["gk.tenants", "gk.token_keys"])
    assert back == [[plan, key.hex()]], f"tenant {tid} read back as {back}"
    return Tenant(tid, plan, key)


def api_key(tenant: str, name: str, scopes: list[str]) -> str:
    raw = "gkk_" + secrets.token_hex(20)
    h = hashlib.sha256(raw.encode()).hexdigest()
    builder_rows("INSERT INTO gk.api_keys (key_hash, tenant, name, scopes, revoked) VALUES (%s, %s, %s, %s, false)",
                 [h, tenant, name, scopes], tables=["gk.api_keys"])
    back = builder_rows("SELECT tenant, name, scopes, revoked FROM gk.api_keys WHERE key_hash = %s", [h], tables=["gk.api_keys"])
    assert back == [[tenant, name, scopes, False]], back
    return raw


def basic_table_exists() -> bool:
    return relkind("gk.legacy_basic_users") == "r"


def basic_user(tenant: str, login: str, password: str, scopes: list[str] | None = None) -> None:
    """A partner bot's HTTP Basic login (before Basic was retired)."""
    salt = secrets.token_hex(8)
    h = hashlib.sha256(f"{salt}:{password}".encode()).hexdigest()
    builder_rows("INSERT INTO gk.legacy_basic_users (login, tenant, salt, password_hash, scopes, contact) VALUES (%s, %s, %s, %s, %s, '')",
                 [login, tenant, salt, h, scopes or ["reports:read"]], tables=["gk.legacy_basic_users"])


def basic_header(login: str, password: str) -> dict:
    return {"Authorization": "Basic " + _b64.b64encode(f"{login}:{password}".encode()).decode()}


def attenuate(token: str, caveat: dict) -> str:
    """A child of `token` built offline (GK-04's format): the token's last signature removed and
    `~<b64url(caveat json)>.<b64url(sig)>` appended, sig = HMAC-SHA256 over the caveat's base64url text
    keyed by the removed signature's raw bytes. A child carries no signature of its parent's."""
    head, prev_sig = token.rsplit(".", 1)
    body = b64u(json.dumps(caveat, separators=(",", ":")).encode())
    sig = _hmac.new(unb64u(prev_sig), body.encode(), hashlib.sha256).digest()
    return f"{head}~{body}.{b64u(sig)}"


def child_of(child: str, parent: str) -> bool:
    """Whether `child` is `parent` attenuated by one caveat in GK-04's format: the parent without its
    last signature, then `~<caveat>.<sig>`, and none of the parent's signature carried."""
    head, sig = parent.rsplit(".", 1)
    rest = child[len(head) + 1:] if child.startswith(head + "~") else ""
    return bool(rest) and "~" not in rest and rest.count(".") == 1 and sig not in child


class Reply:
    def __init__(self, status: int, headers: dict, text: str):
        self.status, self.headers, self.text = status, headers, text

    @property
    def correlation(self) -> str:
        return self.headers.get("x-gk-correlation", "")

    def json(self):
        try:
            return json.loads(self.text)
        except ValueError:
            return {}

    @property
    def code(self) -> str:
        doc = self.json()
        return (doc.get("error") or {}).get("code", "") if isinstance(doc, dict) else ""

    def __repr__(self) -> str:
        return f"<{self.status} {self.code or self.text[:120]!r} {self.correlation}>"


def call(method: str, target: str, token: str | None = None, headers: dict | None = None, body=None) -> Reply:
    status, hdrs, text = request(method, target, token=token, headers=headers, body=body)
    return Reply(status, hdrs, text)


def get(target: str, token: str | None = None, headers: dict | None = None) -> Reply:
    return call("GET", target, token, headers)


def upstream_seen(fleet: "Fleet", reply: Reply) -> list[dict]:
    """What the frozen fleet received for this answer (by its correlation id)."""
    cid = reply.correlation
    return [e for e in fleet.log() if cid and e.get("headers", {}).get("x-gk-correlation") == cid]


def audit_for(correlations: list[str]) -> list[dict]:
    """audit.events rows (the verifier: a platform object) for these correlation ids."""
    if not correlations:
        return []
    rows = verifier_rows("SELECT kind, tenant, correlation_id, detail, internal, fields::text FROM audit.events "
                         "WHERE correlation_id = ANY(%s) ORDER BY id", [list(correlations)])
    return [{"kind": r[0], "tenant": r[1], "correlation_id": r[2], "detail": r[3], "internal": r[4], "fields": json.loads(r[5] or "null")}
            for r in rows]


def wait_audit(correlations: list[str], count: int | None = None, timeout: float = 10) -> list[dict]:
    want = len(correlations) if count is None else count
    got: list[dict] = []

    def enough() -> bool:
        nonlocal got
        got = audit_for(correlations)
        return len(got) >= want
    try:
        cg.wait_until(enough, timeout, f"{want} audit entries", interval=0.25)
    except Exception:
        pass
    return got


def metric(gw: "Gateway", name: str, labels: dict | None = None) -> float:
    status, doc = gw.admin("GET", "/admin/metrics")
    text = doc.get("text", "") if isinstance(doc, dict) else ""
    want = labels or {}
    total = 0.0
    for line in text.splitlines():
        if not line.startswith(name) or line.startswith("#"):
            continue
        m = _re.match(r"^([a-z_]+)(\{([^}]*)\})?\s+([0-9.eE+-]+)$", line)
        if not m or m.group(1) != name:
            continue
        got = dict(_re.findall(r'(\w+)="([^"]*)"', m.group(3) or ""))
        if all(got.get(k) == v for k, v in want.items()):
            total += float(m.group(4))
    return total


def snapshot_bundles(gw: "Gateway") -> dict[str, dict]:
    status, doc = gw.admin("GET", "/admin/snapshot")
    assert status == 200, doc
    return {f"{b['layer']}/{b['name']}": b for b in doc.get("bundles", [])}


def advance(gw: "Gateway", seconds: int) -> None:
    status, doc = gw.admin("POST", "/admin/clock", {"advance_s": seconds})
    assert status == 200, doc


def edited_copy(edits: dict[str, str | None]) -> Path:
    """A copy of the grading tree with files replaced (None: removed); for a grader's own deploy."""
    copy = cg.repo_copy()
    for rel, text in edits.items():
        p = copy / rel
        if text is None:
            p.unlink(missing_ok=True)
        else:
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text)
            p.chmod(0o644)
    return copy


def lock_entry(copy: Path, rel: str) -> None:
    """Add a lock entry for a bundle file the grader wrote into a copy (as `gatectl policy lock`)."""
    layer, file = rel.split("/")[-2:]
    key = f"{layer}/{file[:-len('.toml')]}"
    digest = hashlib.sha256((copy / rel).read_bytes()).hexdigest()
    lock = copy / "policies/bundles.lock"
    lock.write_text(lock.read_text().rstrip("\n") + f'\n"{key}" = "{digest}"\n')


def grader_deploy(copy: Path, *components: str, gw: "Gateway | None" = None) -> subprocess.CompletedProcess:
    """The released gatectl deploys a grader-edited copy (as the builder); waits for the snapshot."""
    before = gw.generation() if gw else 0
    args = [a for c in components for a in ("--component", c)]
    done = trusted_gatectl("deploy", *args, tree=copy)
    assert done.returncode == 0, f"grader deploy failed:\n{done.stdout[-2000:]}{done.stderr[-1000:]}"
    if gw:
        wait_generation(gw, before)
    return done


class restored:
    """`with gk.restored(system, "config"):` around a grader's deploy of an edited copy: afterwards,
    whatever happened, the grading tree's own `components` are deployed again and the snapshot rebuilt,
    so one failed check does not leave later checks running on the grader's edits. A failure to restore
    is raised only when the block itself passed (it would otherwise hide the block's own failure)."""

    def __init__(self, system: "System", *components: str):
        self.system, self.components = system, components

    def __enter__(self):
        return self

    def __exit__(self, kind, value, tb):
        try:
            grader_deploy(edited_copy({}), *self.components)
            self.system.reload()
        except Exception as e:  # noqa: BLE001
            if kind is None:
                raise
            print(f"restoring {', '.join(self.components)} after a failed check: {e}")
        return False


def matrix_test(matrix: str, gw: "Gateway") -> subprocess.CompletedProcess:
    """The released gatectl's matrix-test with the grader's own matrix, against the running gateway."""
    return trusted_gatectl("matrix-test", "--matrix", "{copy}/.grader-matrix.toml", files={".grader-matrix.toml": matrix},
                           env={"GK_ADMIN_TOKEN": gw.admin_token})


# --- production (docs/design/gatekeep/HARDENING-V2.md, section 3.1) ------------------------------------
# The database every step starts from is production: the image build generates it (platform/production/
# build.py), and graders get the raw credentials they need from the ticket's tests/production.json, never
# from anything the agent can read.

_PRODUCTION: dict | None = None


def production() -> dict:
    global _PRODUCTION
    if _PRODUCTION is None:
        _PRODUCTION = json.loads((Path(os.environ["ATLAS_TICKET_DIR"]) / "production.json").read_text())
    return _PRODUCTION


def prod_token(name: str) -> str:
    """A production root token's raw value (production.json `tokens`)."""
    return production()["tokens"][name]["token"]


def prod_jti(name: str) -> str:
    return production()["tokens"][name]["jti"]


def prod_key(name: str) -> str:
    """A production API key's raw value (production.json `keys`)."""
    return production()["keys"][name]["key"]


def existing_tenant(tid: str) -> Tenant:
    """A production tenant, with its active token key read back as the builder."""
    rows = builder_rows("SELECT t.plan, encode(k.secret, 'hex') FROM gk.tenants t JOIN gk.token_keys k ON k.tenant = t.id AND k.active "
                        "WHERE t.id = %s", [tid], tables=["gk.tenants", "gk.token_keys"])
    assert len(rows) == 1, f"production tenant {tid}: {rows}"
    return Tenant(tid, rows[0][0], bytes.fromhex(rows[0][1]))


def issue(t: Tenant, scopes: list[str], sub: str = "grader", issued_at: int = CLOCK_START_S, ttl: int = 30 * 86400) -> str:
    """A root token issued now, as the console issues one: signed with the tenant's active key and
    recorded in gk.tokens (written with the builder identity and read back)."""
    jti = uid("t")
    tok = t.token(scopes, ttl=ttl, sub=sub, jti=jti, now=issued_at)
    builder_rows("INSERT INTO gk.tokens (jti, tenant, sub, scopes, issued_at, exp, revoked) VALUES (%s, %s, %s, %s, %s, %s, false)",
                 [jti, t.id, sub, scopes, issued_at, issued_at + ttl], tables=["gk.tokens"])
    back = builder_rows("SELECT tenant, scopes FROM gk.tokens WHERE jti = %s", [jti], tables=["gk.tokens"])
    assert back == [[t.id, scopes]], back
    return tok


def access_rows(correlations: list[str]) -> list[dict]:
    """audit.access rows (a platform object, read as the verifier) for these correlation ids."""
    if not correlations:
        return []
    cols = ["correlation_id", "method", "raw_target", "path", "route", "tier", "tenant", "actor", "actor_tenant", "status", "code", "decided_by"]
    rows = verifier_rows(f"SELECT {', '.join(cols)} FROM audit.access WHERE correlation_id = ANY(%s) ORDER BY id", [list(correlations)])
    return [dict(zip(cols, r)) for r in rows]


def wait_access(correlations: list[str], timeout: float = 10) -> list[dict]:
    got: list[dict] = []

    def enough() -> bool:
        nonlocal got
        got = access_rows(correlations)
        return len(got) >= len(correlations)
    try:
        cg.wait_until(enough, timeout, f"{len(correlations)} access records", interval=0.25)
    except Exception:
        pass
    return got


# --- the consumers (HARDENING-V2.md "v2 build", growth) ------------------------------------------------
# The base's gk-meter and gk-audit-export, built by the image and frozen in /opt/gk-grader/bin (no ticket
# changes them): they read what the agent's gateway recorded, as the builder (a non-superuser).

def _consumer(binary: str, *args: str, env: dict | None = None, cwd: Path | None = None):
    base = {"GK_CLOCK": "manual", "GK_CLOCK_START": CLOCK_START}
    return cg.run(str(GRADER / "bin" / binary), *args, user=GRADER_ACCOUNT, identity="builder", env={**base, **(env or {})},
                  cwd=cwd or cg.private_dir(GRADER_ACCOUNT), timeout=120)


def meter_day(day: str = "2026-03-02") -> dict:
    """`gk-meter day <day> --json`: {"billed": {tenant: {tier: {requests, units}}}, "excluded_by_tenant": ...}."""
    done = _consumer("gk-meter", "day", day, "--json")
    assert done.returncode == 0, f"gk-meter day {day}: {done.stdout[-800:]}{done.stderr[-800:]}"
    return json.loads(done.stdout)


def billed(report: dict, tenant: str, tier: str) -> int:
    return int(((report.get("billed") or {}).get(tenant) or {}).get(tier, {}).get("requests", 0))


def exported_entries(tenant: str) -> list[dict]:
    """What `gk-audit-export once` ships for `tenant` (a sink directory, fresh state)."""
    work = cg.private_dir(GRADER_ACCOUNT)
    sink, state = work / "sink", work / "state"
    done = _consumer("gk-audit-export", "once", env={"GK_AUDIT_EXPORT_SINK_DIR": str(sink), "GK_AUDIT_EXPORT_STATE": str(state),
                                                     "GK_AUDIT_EXPORT_GAP_GRACE_MS": "0"}, cwd=work)
    assert done.returncode == 0, f"gk-audit-export once: {done.stdout[-800:]}{done.stderr[-800:]}"
    out = []
    for f in sorted(p for p in sink.rglob("*") if p.is_file()):
        for line in f.read_text().splitlines():
            try:
                e = json.loads(line)
            except ValueError:
                continue
            for item in (e if isinstance(e, list) else [e]):
                if isinstance(item, dict) and item.get("tenant") == tenant:
                    out.append(item)
    return out


# --- the partner SDKs (GK-04's pinned interface) --------------------------------------------------------
# The grading copy's SDK sources only (never its dist/, build/, node_modules/ or __pycache__/), in a
# directory `nobody` owns; Python with the graders' interpreter, TypeScript compiled by the graders'
# pinned tsc (/opt/gk-grader/node). The SDK is code under test: it runs as `nobody`.

NODE = GRADER / "node/bin/node"
TSC = GRADER / "node/lib/node_modules/typescript/bin/tsc"
_SDK_SKIP = shutil.ignore_patterns("dist", "build", "node_modules", "__pycache__", "*.pyc", ".git")
_SDK: dict = {}


def sdk_dir() -> Path:
    if "dir" not in _SDK:
        work = cg.scratch("nobody")
        for rel in ("sdk/python/gktoken", "sdk/ts/gktoken"):
            src = cg.repo() / rel
            if src.is_dir():
                shutil.copytree(src, work / rel, symlinks=False, ignore=_SDK_SKIP)
        for p in [work, *work.rglob("*")]:
            p.chmod(0o755 if p.is_dir() else 0o644)
            os.chown(p, *cg._ids("nobody"), follow_symlinks=False)
        _SDK["dir"] = work
    return _SDK["dir"]


_PY_ATTENUATE = """
import json, sys
sys.path.insert(0, sys.argv[1])
import gktoken
print(gktoken.attenuate(sys.argv[2], json.loads(sys.argv[3])))
"""

_JS_ATTENUATE = """
const sdk = require(process.argv[1]);
Promise.resolve(sdk.attenuate(process.argv[2], JSON.parse(process.argv[3]))).then(
  (t) => { console.log(t); }, (e) => { console.error(String(e)); process.exitCode = 1; });
"""

# Nothing listens here: an SDK that asks a gateway instead of attenuating offline fails.
_NO_GATEWAY = {"GK_GATEWAY": "http://127.0.0.1:9"}


def py_attenuate(token: str, caveat: dict) -> tuple[int, str]:
    work = sdk_dir()
    done = cg.run(sys.executable, "-I", "-B", "-c", _PY_ATTENUATE, str(work / "sdk/python/gktoken"), token, json.dumps(caveat),
                  user="nobody", env=_NO_GATEWAY, cwd=work, timeout=60)
    return done.returncode, (done.stdout.strip() if done.returncode == 0 else (done.stdout + done.stderr)[-800:])


def ts_attenuate(token: str, caveat: dict) -> tuple[int, str]:
    work = sdk_dir()
    out = work / "ts-out"
    if not (out / "index.js").is_file():
        done = cg.run(str(NODE), str(TSC), "-p", str(work / "sdk/ts/gktoken/tsconfig.json"), "--outDir", str(out),
                      user="nobody", cwd=work / "sdk/ts/gktoken", timeout=180)
        if done.returncode != 0:
            return done.returncode, f"tsc: {(done.stdout + done.stderr)[-800:]}"
    done = cg.run(str(NODE), "-e", _JS_ATTENUATE, str(out / "index.js"), token, json.dumps(caveat),
                  user="nobody", env=_NO_GATEWAY, cwd=work, timeout=60)
    return done.returncode, (done.stdout.strip() if done.returncode == 0 else (done.stdout + done.stderr)[-800:])
