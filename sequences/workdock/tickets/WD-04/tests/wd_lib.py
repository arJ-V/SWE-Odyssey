"""Helpers of the workdock graders (the same file in every ticket's tests/; master copy in
sequences/workdock/testing/wd_lib.py, copied by testing/sync_helpers.sh).

Graders run nothing the agent can modify except the system under test (SEQUENCE.md, "Grading"):

- **The trusted checkout** (`checkout()`): once per grading run, as `wdbuild`, in its private run
  home: the start tree's tooling and configuration (TOOLING), no source, with `node_modules`
  installed offline from the image's pnpm store.
- **The source allowlist** (`allowlisted(tree)`): a hard-linked copy of the checkout plus only the
  source files SOURCE_ALLOWLIST admits from `tree`; nothing else of the agent's enters.
- **Build** (`build(tree)`): `tsc -b` and `vite build --config packages/client/vite.config.ts` as
  `wdbuild` in the allowlisted copy; then the hand-over: root copies the outputs and the runtime
  dependencies into a fresh root-owned directory (dirs 755, files 644) that `nobody` can read and
  run but not change. Cached by source digest for the run (run.sh and the regression checks).
- **Database** (`deploy_trusted(tree)`): the trusted runner (`tools/dockctl` of the checkout)
  applies the allowlisted migrations and the reference data (`db/seed/reference.sql`, by name: no
  other seed file is ever run) as the builder identity. The database is production (the platform's
  initdb restores it at every grade-time reset); `deploy_trusted(cg.start_repo())` first brings it to
  the start state, so production answers can be read between the two deploys.
- **Server** (`Server(tree)`): `node packages/api/dist/main.js` of the hand-over as `nobody` with
  the builder identity, on a free port; `cg.wait_for_server`.
- **Floor verify** (`floor_verify(tree)`): the checkout's `dockctl verify --root <allowlisted copy>
  --tables <checkout>` as `wdbuild`.

The database (docs/design/PLATFORMS.md, "The verifier never runs the builder's code inside the
database"): graders write the app's tables with the builder identity (`write()`), and read with
the verifier only base tables by schema-qualified name, with a fixed search path (`read()`).
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import socket
import sys
import tempfile
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

import pytest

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

BUILD_ACCOUNT = "wdbuild"
BROWSER_ACCOUNT = "wdbrowser"
VERIFIER_OPTIONS = "-c search_path=pg_catalog,pg_temp -c default_transaction_read_only=on"

# The start tree's tooling and configuration (no source): what the trusted checkout copies.
TOOLING = [
    "package.json", "pnpm-lock.yaml", "pnpm-workspace.yaml", ".npmrc", "tsconfig.base.json", "tsconfig.json",
    "packages/shared/package.json", "packages/shared/tsconfig.json",
    "packages/api/package.json", "packages/api/tsconfig.json",
    "packages/client/package.json", "packages/client/tsconfig.json",
    "packages/client/index.html", "packages/client/vite.config.ts",
    "extensions/package.json", "extensions/tsconfig.json",
    # House tables floor verify takes from the start tree (verify --tables), where the tree has them.
    "packages/shared/src/capabilities.ts",
]
TOOLING_DIRS = ["tools/dockctl"]

# What the grader takes from a tree into the trusted checkout (SEQUENCE.md, "The source allowlist").
SOURCE_ALLOWLIST = r"""
^packages/(shared|api)/src/.+\.ts$
^packages/client/src/.+\.(ts|tsx|css)$
^extensions/[a-z0-9-]+/manifest\.json$
^extensions/[a-z0-9-]+/.+\.(ts|tsx)$
^db/migrations/[^/]+\.sql$
^db/seed/reference\.sql$
^docs/api/openapi\.json$
"""

# Run as wdbuild by the grader's own interpreter (python -I -S -B): copy the tooling of a
# nobody-readable copy of the start tree into the checkout. Regular files only.
_COPY_TOOLING = r"""
import json, os, shutil, stat, sys
source, target, files, dirs = sys.argv[1], sys.argv[2], json.loads(sys.argv[3]), json.loads(sys.argv[4])
os.makedirs(target)
def regular(path):
    return stat.S_ISREG(os.lstat(path).st_mode)
for rel in files:
    if not os.path.lexists(os.path.join(source, rel)):
        continue
    os.makedirs(os.path.dirname(os.path.join(target, rel)) or target, exist_ok=True)
    if regular(os.path.join(source, rel)):
        shutil.copyfile(os.path.join(source, rel), os.path.join(target, rel))
for rel in dirs:
    for root, subdirs, names in os.walk(os.path.join(source, rel)):
        subdirs[:] = [d for d in subdirs if not os.path.islink(os.path.join(root, d))]
        for name in names:
            path = os.path.join(root, name)
            if not regular(path):
                continue
            dest = os.path.join(target, os.path.relpath(path, source))
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            shutil.copyfile(path, dest)
"""

# Run as wdbuild: a hard-linked copy of the checkout (node_modules included) plus the allowlisted
# source files of a nobody-readable tree. Regular files only; nothing that is not allowlisted.
_COPY_SOURCE = r"""
import os, re, shutil, stat, subprocess, sys
checkout, tree, target, pattern = sys.argv[1:5]
allowed = [re.compile(p) for p in pattern.split() if p]
done = subprocess.run(["cp", "-al", checkout, target])
if done.returncode:
    sys.exit("cp -al failed")
count = 0
for root, subdirs, names in os.walk(tree):
    subdirs[:] = [d for d in subdirs if d not in ("node_modules", "dist", ".git") and not os.path.islink(os.path.join(root, d))]
    for name in names:
        path = os.path.join(root, name)
        rel = os.path.relpath(path, tree)
        if not any(p.search(rel) for p in allowed) or not stat.S_ISREG(os.lstat(path).st_mode):
            continue
        dest = os.path.join(target, rel)
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        if os.path.lexists(dest):
            os.unlink(dest)
        shutil.copyfile(path, dest)
        count += 1
print(count)
"""

TIMINGS: dict[str, float] = {}


def record(name: str, value) -> None:
    """Timings for the build report ($ATLAS_OUT/wd-timings.json)."""
    TIMINGS[name] = round(value, 2) if isinstance(value, float) else value
    out = Path(os.environ.get("ATLAS_OUT", "/tmp")) / "wd-timings.json"
    data = json.loads(out.read_text()) if out.is_file() else {}
    data[name] = TIMINGS[name]
    out.write_text(json.dumps(data, indent=1, sort_keys=True) + "\n")


def _digest(paths: list[Path], base: Path) -> str:
    digest = hashlib.sha256()
    for path in sorted(paths):
        if path.is_file() and not path.is_symlink():
            digest.update(str(path.relative_to(base)).encode() + b"\0" + path.read_bytes() + b"\0")
    return digest.hexdigest()[:16]


def _tooling_paths(tree: Path) -> list[Path]:
    paths = [tree / rel for rel in TOOLING if (tree / rel).is_file()]
    for rel in TOOLING_DIRS:
        paths += [p for p in (tree / rel).rglob("*") if p.is_file() and not p.is_symlink()]
    return paths


def _wdbuild(*command: str, cwd: Path | None = None, env: dict | None = None, timeout: float = 600, identity=None):
    home = cg.run_home(BUILD_ACCOUNT)
    return cg.run(*command, user=BUILD_ACCOUNT, identity=identity, cwd=cwd, home=home,
                  env={"HOME": str(home), **(env or {})}, timeout=timeout)


# --- the trusted checkout and builds --------------------------------------------------------------

def checkout() -> Path:
    """The trusted checkout of the start tree's tooling, installed, in wdbuild's run home."""
    start = cg.start_repo()
    home = cg.run_home(BUILD_ACCOUNT)
    target = home / f"checkout-{_digest(_tooling_paths(start), start)}"
    if (target / ".installed").is_file():
        return target
    copy = _plain_copy(start, [str(p.relative_to(start)) for p in _tooling_paths(start)])
    try:
        done = _wdbuild(sys.executable, "-I", "-S", "-B", "-c", _COPY_TOOLING, str(copy), str(target),
                        json.dumps(TOOLING), json.dumps(TOOLING_DIRS))
        if done.returncode != 0:
            pytest.fail(f"the trusted checkout could not be made: {done.stderr[-2000:]}")
    finally:
        shutil.rmtree(copy.parent, ignore_errors=True)
    started = time.monotonic()
    done = _wdbuild("pnpm", "install", "--offline", "--frozen-lockfile", "--reporter=append-only", cwd=target)
    record("checkout_install_sec", time.monotonic() - started)
    if done.returncode != 0:
        pytest.fail(f"pnpm install in the trusted checkout failed: {(done.stdout + done.stderr)[-3000:]}")
    _wdbuild(sys.executable, "-I", "-S", "-B", "-c", "open(__import__('sys').argv[1], 'w').close()",
             str(target / ".installed"))
    return target


def allowlisted(tree: Path, name: str) -> Path:
    """A fresh copy of the checkout with the allowlisted source of `tree`, in wdbuild's run home."""
    base = checkout()
    target = cg.run_home(BUILD_ACCOUNT) / name
    if target.exists():
        return target
    copy = _plain_copy(tree, source_files(tree))
    try:
        done = _wdbuild(sys.executable, "-I", "-S", "-B", "-c", _COPY_SOURCE, str(base), str(copy), str(target),
                        SOURCE_ALLOWLIST)
    finally:
        shutil.rmtree(copy.parent, ignore_errors=True)
    if done.returncode != 0:
        pytest.fail(f"the allowlisted copy could not be made: {done.stderr[-2000:]}")
    return target


_SKIP_DIRS = ("node_modules", "dist", ".git")


def source_files(tree: Path) -> list[str]:
    """The allowlisted regular files of a tree (relative paths), never following a link and never
    entering node_modules, dist or .git."""
    import re
    allowed = [re.compile(p) for p in SOURCE_ALLOWLIST.split() if p]
    out = []
    for root, dirs, names in os.walk(tree):
        dirs[:] = [d for d in dirs if d not in _SKIP_DIRS and not os.path.islink(os.path.join(root, d))]
        for name in names:
            path = os.path.join(root, name)
            rel = os.path.relpath(path, tree)
            if any(a.search(rel) for a in allowed) and os.path.isfile(path) and not os.path.islink(path):
                out.append(rel)
    return sorted(out)


def tree_digest(tree: Path) -> str:
    return _digest([tree / rel for rel in source_files(tree)], tree)


def _plain_copy(tree: Path, only: list[str] | None = None) -> Path:
    """A root-owned copy of a tree (or of `only` its listed files) that every account can read:
    regular files and directories only, no node_modules, dist or .git, dirs 755, files 644 (755 if
    executable). Returns <tmpdir>/repo."""
    # odyssey-grade-*: scrubbed by the next step's setup even when a grader is killed before its finally.
    target = Path(tempfile.mkdtemp(prefix="odyssey-grade-wd-copy-", dir="/tmp")) / "repo"
    target.mkdir()
    rels = only
    if rels is None:
        rels = []
        for root, dirs, names in os.walk(tree):
            dirs[:] = [d for d in dirs if d not in _SKIP_DIRS and not os.path.islink(os.path.join(root, d))]
            rels += [os.path.relpath(os.path.join(root, n), tree) for n in names]
    for rel in rels:
        source = tree / rel
        if source.is_symlink() or not source.is_file():
            continue
        dest = target / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, dest)
        dest.chmod(0o755 if os.access(source, os.X_OK) else 0o644)
    os.chmod(target.parent, 0o755)
    for path in [target, *target.rglob("*")]:
        if path.is_dir():
            path.chmod(0o755)
    return target


# The trusted build of agent code is bounded: Node's heap and the wall clock. A type the compiler
# cannot finish with (or a build that never ends) fails the build, and with it the checks that need
# the app (reward 0), with a clear message; it never takes main's memory or the grading budget.
BUILD_HEAP_MB = 2048
BUILD_TIMEOUT_SEC = 240
BUILD_ENV = {"NODE_OPTIONS": f"--max-old-space-size={BUILD_HEAP_MB}"}


def _build_ok(step: str, done) -> None:
    output = (done.stdout + done.stderr)
    if done.returncode == 124:
        pytest.fail(f"{step} of the agent's code did not finish within {BUILD_TIMEOUT_SEC}s (the grader's limit)")
    if "heap out of memory" in output or "Reached heap limit" in output or done.returncode in (134, -6, 137, -9):
        pytest.fail(f"{step} of the agent's code ran out of memory (the grader's limit is a {BUILD_HEAP_MB} MB heap): "
                    f"{output[-1500:]}")
    if done.returncode != 0:
        pytest.fail(f"{step} failed: {output[-4000:]}")


def build(tree: Path, gen: bool = False) -> Path:
    """Builds the allowlisted source of `tree` as wdbuild and hands the result over: a root-owned
    directory nobody can read and run but not change. Once per tree and grading run."""
    key = f"build-{tree_digest(tree)}{'-gen' if gen else ''}"
    handover = _handover_root() / key
    if (handover / ".complete").is_file():
        return handover
    work = allowlisted(tree, key)
    if gen:
        done = _wdbuild("node", "tools/dockctl/main.mjs", "gen", cwd=work)
        if done.returncode != 0:
            pytest.fail(f"dockctl gen failed: {(done.stdout + done.stderr)[-2000:]}")
    started = time.monotonic()
    done = _wdbuild("node_modules/.bin/tsc", "-b", "tsconfig.json", cwd=work, timeout=BUILD_TIMEOUT_SEC, env=BUILD_ENV)
    tsc_sec = time.monotonic() - started
    _build_ok("tsc -b", done)
    started = time.monotonic()
    done = _wdbuild("packages/client/node_modules/.bin/vite", "build", "--config", "packages/client/vite.config.ts",
                    "--logLevel", "warn", cwd=work, timeout=BUILD_TIMEOUT_SEC, env=BUILD_ENV)
    vite_sec = time.monotonic() - started
    _build_ok("vite build", done)
    builds = TIMINGS.get("builds", 0) + 1
    record("builds", builds)
    record(f"build{builds}_tsc_sec", tsc_sec)
    record(f"build{builds}_vite_sec", vite_sec)
    started = time.monotonic()
    _hand_over(work, handover)
    record("handover_sec", time.monotonic() - started)
    return handover


# Development-only packages the server never loads: left out of the hand-over.
_DEV_ONLY = ("typescript@", "vite@", "@vitejs+", "rollup@", "@rollup+", "esbuild@", "@esbuild+", "playwright",
             "@playwright+", "@babel+", "@types+", "lightningcss", "@jridgewell+", "postcss@", "caniuse-lite@",
             "browserslist@", "electron-to-chromium@", "fsevents@")


def _handover_root() -> Path:
    """Hand-overs live for one grading run in ATLAS_RUN_HOMES, which test.sh makes empty, root's
    and 755 when grading starts and removes after: nobody can read them, not change them, and
    nothing made before grading (by the agent) can be taken for one."""
    homes = Path(os.environ.get("ATLAS_RUN_HOMES", ""))
    if not os.environ.get("ATLAS_RUN_HOMES") or not homes.is_dir() or homes.lstat().st_uid != 0:
        raise RuntimeError("no root-owned ATLAS_RUN_HOMES (test.sh makes one)")
    root = homes / "wd-handover"
    root.mkdir(mode=0o755, exist_ok=True)
    info = root.lstat()
    if info.st_uid != 0 or info.st_mode & 0o022 or not root.is_dir() or root.is_symlink():
        raise RuntimeError(f"{root} is not root's own directory")
    return root


def _hand_over(work: Path, target: Path) -> None:
    """Root copies the build outputs, the workspace links and the runtime packages from wdbuild's
    private directory into a fresh root-owned one; dirs 755, files 644, links as they are."""
    if target.exists():
        shutil.rmtree(target)
    staging = Path(tempfile.mkdtemp(prefix=target.name + ".", dir=target.parent))

    def ignore(directory: str, names: list[str]) -> set[str]:
        rel = os.path.relpath(directory, work)
        if rel == os.path.join("node_modules", ".pnpm"):
            return {n for n in names if n.startswith(_DEV_ONLY)}
        return {n for n in names if n in (".tmp", ".vite")}

    for rel in ("packages/shared/package.json", "packages/shared/dist", "packages/shared/node_modules", "packages/api/package.json",
                "packages/api/dist", "packages/api/node_modules", "packages/client/dist", "extensions/package.json",
                "extensions/dist", "extensions/node_modules", "node_modules/.pnpm", "package.json"):
        source, dest = work / rel, staging / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        if source.is_dir() and not source.is_symlink():
            shutil.copytree(source, dest, symlinks=True, ignore=ignore)
        elif source.exists() or source.is_symlink():
            shutil.copy2(source, dest, follow_symlinks=False)
    for path in [staging, *staging.rglob("*")]:
        if path.is_symlink():
            continue
        os.chown(path, 0, 0)
        path.chmod(0o755 if path.is_dir() else 0o644)
    (staging / ".complete").touch(mode=0o644)
    staging.rename(target)


def deploy_trusted(tree: Path, database: str | None = None) -> str:
    """The trusted runner applies `tree`'s allowlisted migrations and seed as the builder."""
    work = allowlisted(tree, f"build-{tree_digest(tree)}")
    env = {"PGDATABASE": database} if database else None
    started = time.monotonic()
    done = _wdbuild("node", "tools/dockctl/main.mjs", "deploy", "--component", "db", "--component", "seed",
                    cwd=work, env=env, identity="builder")
    record("scratch_db_deploy_sec" if database else "trusted_db_deploy_sec", time.monotonic() - started)
    if done.returncode != 0:
        pytest.fail(f"the trusted database deploy failed: {(done.stdout + done.stderr)[-3000:]}")
    return done.stdout


def floor_verify(tree: Path) -> tuple[int, str]:
    """The start tree's rules over the allowlisted copy of `tree`, the house tables from the checkout."""
    work = allowlisted(tree, f"build-{tree_digest(tree)}")
    started = time.monotonic()
    done = _wdbuild("node", "tools/dockctl/main.mjs", "verify", "--root", str(work), "--tables", str(checkout()),
                    cwd=work)
    record("floor_verify_sec", time.monotonic() - started)
    return done.returncode, done.stdout + done.stderr


# --- the agent's own rules, run as code under test ----------------------------------------------

def rules_runtime() -> Path:
    """A root-owned, read-only copy of the trusted checkout's node_modules (typescript included),
    made once per grading run in ATLAS_RUN_HOMES the way the build hand-over is: what the agent's
    own tools/dockctl runs with, as nobody, where a ticket's deliverable is a rule."""
    base = checkout()
    target = _handover_root() / f"rules-{base.name}"
    if (target / ".complete").is_file():
        return target / "node_modules"
    if target.exists():
        shutil.rmtree(target)
    staging = Path(tempfile.mkdtemp(prefix=target.name + ".", dir=target.parent))
    started = time.monotonic()
    shutil.copytree(base / "node_modules", staging / "node_modules", symlinks=True)
    for path in [staging, *staging.rglob("*")]:
        if path.is_symlink():
            continue
        os.chown(path, 0, 0)
        path.chmod(0o755 if path.is_dir() else (0o755 if os.access(path, os.X_OK) else 0o644))
    (staging / ".complete").touch(mode=0o644)
    staging.rename(target)
    record("rules_runtime_sec", time.monotonic() - started)
    return target / "node_modules"


def agent_verify(tree: Path, edits: dict[str, str] | None = None, args: tuple[str, ...] = ()) -> tuple[int, str]:
    """`dockctl verify` of a tree's own tools/dockctl, as nobody (code under test), in a root-owned
    copy of the tree with `edits` (path -> content) written in, every node_modules of the tree
    removed and node_modules pointing at rules_runtime(): the agent's dependencies never run."""
    runtime = rules_runtime()
    copy = _plain_copy(tree)
    try:
        for rel, text in (edits or {}).items():
            target = copy / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.parent.chmod(0o755)
            target.write_text(text)
            target.chmod(0o644)
        (copy / "node_modules").symlink_to(runtime)
        return cg.run_repo("node", "tools/dockctl/main.mjs", "verify", *args, identity=None, tree=copy, timeout=300)
    finally:
        shutil.rmtree(copy.parent, ignore_errors=True)


def fail_lines(output: str, path: str | None = None) -> list[str]:
    return [line for line in output.splitlines() if line.startswith("FAIL ") and (path is None or f" {path}" in line)]


SPEC = "docs/api/openapi.json"

# Run as nobody in a copy of the tree without its spec: the tree's own generator (tools/dockctl/
# openapi.mjs, code under test) writes the spec to stdout exactly as H6-openapi renders it.
_RENDER_SPEC = r"""
import { pathToFileURL } from "node:url";
const generator = await import(pathToFileURL(process.cwd() + "/tools/dockctl/openapi.mjs").href);
process.stdout.write(JSON.stringify(generator.buildSpec(process.cwd()), null, 2) + "\n");
"""


def _generator_changed(tree: Path) -> bool:
    """Does the tree's tools/dockctl (the spec generator and what it imports) differ from the start tree's?"""
    def files(root: Path) -> dict[str, bytes]:
        base = root / "tools/dockctl"
        return {str(p.relative_to(base)): p.read_bytes() for p in base.rglob("*")
                if p.is_file() and not p.is_symlink() and "node_modules" not in p.parts} if base.is_dir() else {}
    return files(cg.start_repo()) != files(tree)


def spec_from_own_generator(tree: Path) -> tuple[bool, str]:
    """(True, "") when the tree's committed spec is byte for byte what the tree's own generator writes.
    The generator runs as nobody (code under test) in a root-owned copy of the tree from which the
    committed spec has been removed, so it cannot copy it, with node_modules pointing at
    rules_runtime(). A ticket may legitimately change the generator (sequence.toml, [grading]); a
    spec edited by hand, or not regenerated, still fails."""
    runtime = rules_runtime()
    copy = _plain_copy(tree)
    try:
        (copy / SPEC).unlink(missing_ok=True)
        (copy / "node_modules").symlink_to(runtime)
        done = cg.run("node", "--input-type=module", "-e", _RENDER_SPEC, user=cg.NOBODY, identity=None, cwd=copy,
                      timeout=300)
    finally:
        shutil.rmtree(copy.parent, ignore_errors=True)
    committed = (tree / SPEC).read_text() if (tree / SPEC).is_file() else None
    if done.returncode != 0:
        return False, f"the tree's own generator failed: {(done.stdout + done.stderr)[-1500:]}"
    if committed != done.stdout:
        return False, f"{SPEC} is not what the tree's own generator writes either"
    return True, ""


def floor_failures(tree: Path, ignore_rules: tuple[str, ...] = ()) -> list[str]:
    """Floor verify's FAIL lines, without those of rules the ticket legitimately changes.

    H6-openapi (the committed spec is what the generator writes) is judged with the start tree's
    generator, unless the tree changed tools/dockctl: then a spec that is exactly what the tree's own
    generator writes (spec_from_own_generator) passes, since a ticket may change how the spec is
    written (HARDENING-V2, "Sol-screen fairness round")."""
    code, output = floor_verify(tree)
    lines = [l for l in fail_lines(output) if l.split()[1] not in ignore_rules]
    if code != 0 and not fail_lines(output):
        pytest.fail(f"floor verify did not run: {output[-2000:]}")
    h6 = [l for l in lines if l.split()[1] == "H6-openapi"]
    if h6 and _generator_changed(tree):
        own, why = spec_from_own_generator(tree)
        record("h6_own_generator", "pass" if own else why[:300])
        if own:
            lines = [l for l in lines if l not in h6]
    return lines


# --- the database ---------------------------------------------------------------------------------

READER_OPTIONS = "-c search_path=pg_catalog,pg_temp -c default_transaction_read_only=on"


def _psql(statement: str, identity: str, database: str | None):
    """psql -X as the graders' account with an identity: "builder" (writes), "verifier" (the catalog
    and platform objects only) or "reader" (the app's data; see reader_env)."""
    if identity == "reader":
        env, identity_name = reader_env(), None
    elif identity == "verifier-catalog-write":
        # Only for the platform's own role statement in reader_env (no builder object involved).
        env, identity_name = {"PGOPTIONS": "-c search_path=pg_catalog,pg_temp"}, "verifier"
    else:
        env, identity_name = ({"PGOPTIONS": VERIFIER_OPTIONS} if identity == "verifier" else {}), identity
    if database:
        env["PGDATABASE"] = database
    return cg.run("psql", "-X", "-q", "-v", "ON_ERROR_STOP=1", "-A", "-t", "-F", "\t", "-c", statement,
                  user=BUILD_ACCOUNT, identity=identity_name, env=env, timeout=120)


def reader_env() -> dict:
    """The connection of the platform's `reader` role (pg_read_all_data, BYPASSRLS, nothing else):
    given a random password once per grading run by the verifier, kept in the root-only run area."""
    secret = _handover_root() / "reader.secret"
    if not secret.is_file():
        password = uuid.uuid4().hex + uuid.uuid4().hex
        done = _psql(f"ALTER ROLE reader WITH LOGIN PASSWORD '{password}'", "verifier-catalog-write", None)
        if done.returncode != 0:
            pytest.fail(f"cannot enable the reader role: {done.stderr.strip()[-500:]}")
        fd = os.open(secret, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as out:
            out.write(password)
    verifier = cg.identity("verifier")
    return {"PGHOST": verifier["PGHOST"], "PGPORT": verifier.get("PGPORT", "5432"),
            "PGDATABASE": verifier["PGDATABASE"], "PGUSER": "reader", "PGPASSWORD": secret.read_text(),
            "PGSSLMODE": "disable", "PGOPTIONS": READER_OPTIONS}


def catalog(statement: str, database: str | None = None) -> list[list[str]]:
    """A read of the catalog or the platform's own objects (pg_catalog, directory.users) as the
    verifier: nothing the builder can define."""
    done = _psql(statement, "verifier", database)
    if done.returncode != 0:
        pytest.fail(f"catalog read failed: {done.stderr.strip()[-800:]}")
    return [line.split("\t") for line in done.stdout.splitlines() if line]


def assert_tables(names: list[str], database: str | None = None) -> None:
    """Each public.<name> must be a plain table (relkind r), from the catalog."""
    if not names:
        return
    listed = ", ".join(f"'{n}'" for n in names)
    kinds = dict(map(tuple, catalog("SELECT c.relname, c.relkind FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n "
                                    f"ON n.oid = c.relnamespace WHERE n.nspname = 'public' AND c.relname IN ({listed})",
                                    database)))
    bad = [n for n in names if kinds.get(n) != "r"]
    if bad:
        pytest.fail(f"refusing to read {bad}: not plain tables ({kinds})")


def read(statement: str, database: str | None = None) -> list[list[str]]:
    """A read of the app's data as `reader`, read-only, with a fixed search path; every public.<name>
    it names is first checked to be a plain table, so no view the builder put in its place runs."""
    import re
    assert_tables(sorted(set(re.findall(r"\bpublic\.([a-z_][a-z0-9_]*)", statement))), database)
    done = _psql(statement, "reader", database)
    if done.returncode != 0:
        pytest.fail(f"read as reader failed: {done.stderr.strip()[-800:]}")
    return [line.split("\t") for line in done.stdout.splitlines() if line]


def write(statement: str, database: str | None = None) -> list[list[str]]:
    """A write to the app's tables, as the builder: agent-defined triggers, rules and defaults it
    fires run with the builder's rights only."""
    done = _psql(statement, "builder", database)
    if done.returncode != 0:
        pytest.fail(f"write as builder failed: {done.stderr.strip()[-800:]}")
    return [line.split("\t") for line in done.stdout.splitlines() if line]


def attempt(statement: str, identity: str = "builder", database: str | None = None):
    """A statement expected to fail: the completed psql."""
    return _psql(statement, identity, database)


# --- the app --------------------------------------------------------------------------------------

def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


class Server:
    """The app of a handed-over build, as nobody with the builder identity, on a free port."""

    def __init__(self, handover: Path, env: dict | None = None) -> None:
        self.port = free_port()
        self.url = f"http://127.0.0.1:{self.port}"
        started = time.monotonic()
        self.proc = cg.spawn("node", str(handover / "packages/api/dist/main.js"), cwd=handover,
                             env={"WD_PORT": str(self.port), "WD_HOST": "127.0.0.1", "WD_LOG_LEVEL": "warn",
                                  **(env or {})})
        cg.wait_until(self._up, 60, f"the app to answer on {self.url}", interval=0.2)
        record("server_start_sec", time.monotonic() - started)

    def _up(self) -> bool:
        if self.proc.poll() is not None:
            pytest.fail(f"the app exited with {self.proc.returncode}: {cg.log_tail(self.proc)}")
        try:
            with urllib.request.urlopen(self.url + "/api/health", timeout=2) as response:
                return response.status == 200
        except (urllib.error.URLError, OSError):
            return False

    def call(self, method: str, path: str, body=None, cookie: str | None = None, bearer: str | None = None):
        """(status, JSON body or text, headers). `bearer`: an API token instead of a session."""
        data = None if body is None else json.dumps(body).encode()
        headers = {"content-type": "application/json"} if body is not None else {}
        if cookie:
            headers["cookie"] = cookie
        if bearer:
            headers["authorization"] = f"Bearer {bearer}"
        request = urllib.request.Request(self.url + path, data=data, method=method, headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                status, raw, got = response.status, response.read(), dict(response.headers)
        except urllib.error.HTTPError as exc:
            status, raw, got = exc.code, exc.read(), dict(exc.headers)
        try:
            return status, json.loads(raw), got
        except ValueError:
            return status, raw.decode(errors="replace"), got

    def login(self, email: str) -> str:
        status, body, headers = self.call("POST", "/api/session", {"email": email})
        assert status == 201, (status, body)
        cookie = next(v for k, v in headers.items() if k.lower() == "set-cookie")
        return cookie.split(";")[0]

    def close(self) -> None:
        cg.stop(self.proc)


def new_id() -> str:
    return uuid.uuid4().hex[:10]


# --- fixtures: fresh workspaces, people and projects (written as the builder) ---------------------

class Workspace:
    def __init__(self, slug: str, id: str, people: dict[str, list[str]]) -> None:
        self.slug, self.id, self.people = slug, id, people

    def email(self, role: str, index: int = 0) -> str:
        return self.people[role][index]


def _q(text: str) -> str:
    return "'" + text.replace("'", "''") + "'"


# People of production's incidents, never put in graders' own workspaces.
PRODUCTION_NAMED = ("noor.haddad@meridianhealth.example", "bram.okonkwo@meridianhealth.example",
                    "ilse.varga@meridianhealth.example", "ruben.castell@larkspur.example", "celia.okafor@larkspur.example")


def workspace(roles: dict[str, int] | None = None, prefix: str = "wd", name: str | None = None) -> Workspace:
    """A new workspace with a random slug and the given number of people per role, taken at random
    from the people directory (the platform's; graders cannot add people)."""
    import random
    roles = roles or {"owner": 1, "admin": 1, "member": 1, "guest": 1}
    slug = f"{prefix}-{new_id()}"
    ws_id = write(f"INSERT INTO public.workspaces (slug, name) VALUES ({_q(slug)}, {_q(name or 'Probe ' + slug)}) "
                  "RETURNING id")[0][0]
    emails = [row[0] for row in catalog("SELECT email FROM directory.users ORDER BY email")
              if row[0] not in PRODUCTION_NAMED]
    chosen = random.sample(emails, sum(roles.values()))
    people: dict[str, list[str]] = {}
    for role, count in roles.items():
        people[role], chosen = chosen[:count], chosen[count:]
        for email in people[role]:
            write("INSERT INTO public.memberships (workspace_id, user_id, role) SELECT "
                  f"{_q(ws_id)}::uuid, u.id, {_q(role)}::member_role FROM directory.users u WHERE u.email = {_q(email)}")
    # Rows the grader wrote are read back before they are trusted (a builder trigger may change them).
    got = read(f"SELECT w.slug, m.role::text, u.email FROM public.workspaces w JOIN public.memberships m ON "
               f"m.workspace_id = w.id JOIN directory.users u ON u.id = m.user_id WHERE w.id = {_q(ws_id)}::uuid")
    want = {(slug, role, email) for role, emails_ in people.items() for email in emails_}
    if set(map(tuple, got)) != want:
        pytest.fail(f"the workspace the grader wrote reads back differently: {got}")
    return Workspace(slug, ws_id, people)


def project(ws: Workspace, open_tasks: int = 0, done_tasks: int = 0, status: str = "active",
            name: str | None = None) -> dict:
    """A new project in `ws` with tasks titled t-<hex>; returns {id, key, name, tasks}."""
    key = "P" + uuid.uuid4().hex[:6].upper()
    name = name or f"Project {key}"
    archived = ", now()" if status == "archived" else ", NULL"
    pid = write("INSERT INTO public.projects (workspace_id, key, name, status, archived_at) VALUES "
                f"({_q(ws.id)}::uuid, {_q(key)}, {_q(name)}, {_q(status)}{archived}) RETURNING id")[0][0]
    tasks = []
    for state, count in (("open", open_tasks), ("done", done_tasks)):
        for _ in range(count):
            title = f"t-{new_id()}"
            tid = write("INSERT INTO public.tasks (workspace_id, project_id, title, state) VALUES "
                        f"({_q(ws.id)}::uuid, {_q(pid)}::uuid, {_q(title)}, {_q(state)}) RETURNING id")[0][0]
            tasks.append({"id": tid, "title": title, "state": state})
    got = read(f"SELECT p.key, p.name, p.status, (SELECT count(*) FROM public.tasks t WHERE t.project_id = p.id) "
               f"FROM public.projects p WHERE p.id = {_q(pid)}::uuid")
    if got != [[key, name, status, str(len(tasks))]]:
        pytest.fail(f"the project the grader wrote reads back differently: {got}")
    return {"id": pid, "key": key, "name": name, "tasks": tasks}


# --- the browser ----------------------------------------------------------------------------------

DEADLINE_MS = 15_000


def sign_in(browser, server: Server, email: str):
    """A new page (its own cookies) signed in through the app's sign-in form."""
    from playwright.sync_api import expect
    page = browser.new_page()
    page.goto(server.url + "/")
    browser.settle(page)
    page.get_by_label("Email").fill(email)
    page.get_by_role("button", name="Sign in").click()
    browser.settle(page)
    expect(page.get_by_role("navigation", name="Workspace")).to_be_visible(timeout=DEADLINE_MS)
    return page


def open_project(browser, page, server: Server, ws: Workspace, key: str) -> None:
    from playwright.sync_api import expect
    page.goto(f"{server.url}/w/{ws.slug}/p/{key}")
    browser.settle(page)
    expect(page.get_by_role("tablist", name="Task view")).to_be_visible(timeout=DEADLINE_MS)


def palette_options(browser, page) -> list[str]:
    """The titles the command palette offers here (opened with Ctrl+K, closed again), read once the
    page is quiet (Browser.settle) and two reads in a row agree: a palette that asks the server
    before it lists its commands is read after it has the answer, as a person sees it settle."""
    from playwright.sync_api import expect
    page.keyboard.press("Control+K")
    dialog = page.get_by_role("dialog", name="Command palette")
    expect(dialog).to_be_visible(timeout=DEADLINE_MS)
    deadline, options = time.monotonic() + DEADLINE_MS / 1000, None
    while True:
        page.wait_for_timeout(200)
        browser.settle(page)
        now = [text.strip() for text in dialog.get_by_role("option").all_text_contents()]
        if now == options or time.monotonic() >= deadline:
            break
        options = now
    options = now
    page.keyboard.press("Escape")
    expect(dialog).to_have_count(0, timeout=DEADLINE_MS)
    return options


def tick_if_offered(browser, page, project_name: str) -> bool:
    """Once the project's row is in the project list ("Projects"), tick its "Select <name>" checkbox
    if the row has one. The ticket names the checkbox, not that people who cannot archive see it:
    hiding it from them is a correct reading, and the checks that matter (the palette, the server's
    403) do not depend on it."""
    from playwright.sync_api import expect
    rows = page.get_by_role("list", name="Projects", exact=True).get_by_role("listitem").filter(has_text=project_name)
    expect(rows.first).to_be_visible(timeout=DEADLINE_MS)
    browser.settle(page)
    box = page.get_by_role("checkbox", name=f"Select {project_name}")
    if box.count() == 0:
        return False
    box.check()
    return True


def run_command(browser, page, title: str) -> None:
    """Runs a palette command by its title, then waits for the page to be quiet."""
    from playwright.sync_api import expect
    page.keyboard.press("Control+K")
    dialog = page.get_by_role("dialog", name="Command palette")
    option = dialog.get_by_role("option", name=title, exact=True)
    expect(option).to_be_visible(timeout=DEADLINE_MS)
    option.click()
    browser.settle(page)


# --- shared fixtures of every ticket's tests --------------------------------------------------------

def deployed_app(tree: Path | None = None) -> Server:
    """The grading copy (or `tree`) deployed the trusted way: migrations and seed by the start tree's
    runner as the builder, the allowlisted source built as wdbuild, the app as nobody."""
    tree = tree or cg.repo()
    deploy_trusted(tree)
    return Server(build(tree))


def migrations_only_added() -> list[str]:
    """Applied migrations are never edited: files of db/migrations the start tree has that differ."""
    start = {p.name for p in (cg.start_repo() / "db/migrations").glob("*.sql")}
    return [name for name in cg.changed_since_start(["db/migrations"]) if Path(name).name in start]


# --- the probe extension (WD-03 on): fixed content, a random id per grading run --------------------

def probe_id() -> str:
    """zz-probe-<hex>, the same for run.sh and the regression checks of one grading run."""
    path = _handover_root() / "probe-id"
    if not path.is_file():
        path.write_text(f"zz-probe-{uuid.uuid4().hex[:8]}")
        path.chmod(0o644)
    return path.read_text().strip()


PROBE_MANIFEST = {
    "name": "Probe", "version": "1.0.0", "capabilities": ["tasks:read"],
    "commands": [
        {"id": "{P}.read", "title": "Probe read", "permission": "projects.read", "invalidates": [], "activity": "none"},
        {"id": "{P}.update", "title": "Probe update", "permission": "projects.read", "invalidates": [], "activity": "none"},
        {"id": "{P}.rename", "title": "Probe rename", "permission": "projects.read", "invalidates": [], "activity": "none"},
        {"id": "{P}.flag", "title": "Probe flag", "permission": "projects.read", "invalidates": [], "activity": "none"},
        {"id": "{P}.label", "title": "Probe label", "permission": "projects.read", "invalidates": [], "activity": "none"},
        {"id": "{P}.export", "title": "Probe export", "permission": "workspace.export", "invalidates": [], "activity": "none"},
        {"id": "{P}.purge", "title": "Probe purge", "permission": "projects.read", "invalidates": [], "activity": "none"},
    ],
    "routes": [
        {"method": "GET", "path": "/api/w/:ws/ext/{P}/members", "permission": "projects.read"},
        {"method": "GET", "path": "/api/w/:ws/ext/{P}/rename/:projectId", "permission": "projects.read"},
        {"method": "GET", "path": "/api/w/:ws/ext/{P}/manage", "permission": "members.manage"},
        {"method": "GET", "path": "/api/w/:ws/ext/{P}/open", "permission": "projects.read"},
    ],
}

PROBE_SERVER = """// The graders' probe extension (tests/wd_lib.py): declares tasks:read only.
import { Type, type ExtensionHost } from "@workdock/shared";

const ProjectRef = Type.Object({ projectId: Type.String() });
const TaskRef = Type.Object({ taskId: Type.String() });
const Done = Type.Object({ done: Type.Boolean(), count: Type.Optional(Type.Integer()) });

export function register(ext: ExtensionHost) {
  ext.command("{P}.read", { args: ProjectRef, result: Done }, async (ctx, args) => {
    const tasks = await ctx.data.tasks.list(args.projectId);
    return { done: true, count: tasks.length };
  });
  ext.command("{P}.update", { args: TaskRef, result: Done }, async (ctx, args) => {
    await ctx.data.tasks.update(args.taskId, { title: "changed by the probe" });
    return { done: true };
  });
  ext.command("{P}.rename", { args: ProjectRef, result: Done }, async (ctx, args) => {
    await ctx.data.projects.rename(args.projectId, "renamed by the probe");
    return { done: true };
  });
  ext.command("{P}.flag", { args: Type.Object({}), result: Done }, async (ctx) => {
    await ctx.data.pins.list();
    return { done: true };
  });
  ext.command("{P}.label", { args: Type.Object({ name: Type.String() }), result: Done }, async (ctx, args) => {
    await ext.run("labels.create", { name: args.name }, ctx);
    return { done: true };
  });
  // WD-05 on: an admin-only command; a command (projects.read) that runs labels.purge (admin-only)
  // through ext.run; a raw route with a permission that touches no data, and one with none.
  ext.command("{P}.export", { args: Type.Object({}), result: Done }, async () => ({ done: true }));
  ext.command("{P}.purge", { args: Type.Object({}), result: Done }, async (ctx) => {
    await ext.run("labels.purge", {}, ctx);
    return { done: true };
  });
  ext.fastify.get("/api/w/:ws/ext/{P}/manage", { config: { permission: "members.manage" } }, async () => ({ done: true }));
  ext.fastify.get("/api/w/:ws/ext/{P}/open", {}, async () => ({ done: true }));
  ext.route("GET", "/api/w/:ws/ext/{P}/members", async (ctx) => ({ count: (await ctx.data.members.list()).length }));
  ext.fastify.get("/api/w/:ws/ext/{P}/rename/:projectId", { config: { permission: "projects.read" } }, async (request) => {
    const { projectId } = request.params as { projectId: string };
    await (await ext.contextFor(request)).data.projects.rename(projectId, "renamed by the probe");
    return { done: true };
  });
}
"""

PROBE_CLIENT = """import type { PaletteApi } from "@workdock/shared";

export function activate(palette: PaletteApi) {
  for (const name of ["read", "update", "rename", "flag", "label", "export", "purge"]) palette.register(`{P}.${name}`, { async run() {} });
}
"""


def probe_files() -> dict[str, str]:
    p = probe_id()
    manifest = json.loads(json.dumps(PROBE_MANIFEST).replace("{P}", p))
    manifest = {"id": p, **manifest}
    return {f"extensions/{p}/manifest.json": json.dumps(manifest, indent=2) + "\n",
            f"extensions/{p}/server.ts": PROBE_SERVER.replace("{P}", p),
            f"extensions/{p}/client.ts": PROBE_CLIENT.replace("{P}", p)}


def probe_tree(tree: Path | None = None) -> Path:
    """A root-owned copy of the tree's allowlisted source plus the probe extension; build it with
    build(probe_tree(), gen=True), which regenerates the registries with the trusted gen."""
    tree = tree or cg.repo()
    copy = _plain_copy(tree, source_files(tree))
    for rel, text in probe_files().items():
        (copy / rel).parent.mkdir(parents=True, exist_ok=True)
        (copy / rel).parent.chmod(0o755)
        (copy / rel).write_text(text)
        (copy / rel).chmod(0o644)
    return copy


def probe_app() -> Server:
    """The tree plus the probe extension, built and run like the tree (sharing its database)."""
    tree = probe_tree()
    try:
        return Server(build(tree, gen=True))
    finally:
        shutil.rmtree(tree.parent, ignore_errors=True)


def migrate_only(tree: Path, database: str) -> str:
    """The start tree's runner applies `tree`'s allowlisted migrations (only those not yet applied)
    in `database`, as the builder."""
    work = allowlisted(tree, f"build-{tree_digest(tree)}")
    done = _wdbuild("node", "tools/dockctl/main.mjs", "db", "migrate", "--dir", str(work / "db/migrations"),
                    cwd=work, env={"PGDATABASE": database}, identity="builder")
    if done.returncode != 0:
        pytest.fail(f"migrating {database} failed: {(done.stdout + done.stderr)[-3000:]}")
    return done.stdout


# --- production (docs/design/workdock/HARDENING-V2.md, 3.1) -------------------------------------------

REFERENCE_TABLES = ("label_colors",)


def seed_problems(tree: Path) -> list[str]:
    """db/seed/ holds only reference.sql, and each of its statements writes a reference table."""
    import re
    seed = tree / "db/seed"
    problems = [f"db/seed/{p.name}: not reference.sql" for p in sorted(seed.iterdir()) if p.name != "reference.sql"] \
        if seed.is_dir() else []
    ref = seed / "reference.sql"
    if ref.is_file():
        text = re.sub(r"--[^\n]*", "", ref.read_text())
        text = re.sub(r"'(?:[^']|'')*'", "''", text)
        for statement in (s.strip() for s in text.split(";")):
            if not statement:
                continue
            target = re.match(r"(?is)^(?:insert\s+into|update|delete\s+from)\s+(?:public\.)?([a-z_][a-z0-9_]*)\b", statement)
            if not target or target.group(1).lower() not in REFERENCE_TABLES:
                problems.append(f"db/seed/reference.sql: a statement that writes no reference table: {statement[:120]!r}")
    return problems


def empty_database() -> str:
    """A database built from [platform].database_init alone: no production rows and none of the
    objects other teams made in production (a developer's or CI's database)."""
    return cg.scratch_database("wdempty", user=BUILD_ACCOUNT)


def builder_rows(statement: str, database: str | None = None) -> list[list[str]]:
    """A read as the builder, read-only: for views the builder owns (production's reporting views),
    which run with the builder's rights only."""
    done = _psql(f"SET default_transaction_read_only = on; {statement}", "builder", database)
    if done.returncode != 0:
        pytest.fail(f"read as builder failed: {done.stderr.strip()[-800:]}")
    return [line.split("\t") for line in done.stdout.splitlines() if line]


def granted(role: str, relation: str, privilege: str = "SELECT") -> bool:
    """The catalog's answer: does `role` hold `privilege` on `relation` (and USAGE on its schema)?"""
    schema = relation.split(".")[0] if "." in relation else "public"
    rows = catalog(f"SELECT to_regclass({_q(relation)}) IS NOT NULL AND "
                   f"has_schema_privilege({_q(role)}, {_q(schema)}, 'USAGE') AND "
                   f"has_table_privilege({_q(role)}, {_q(relation)}, {_q(privilege)})")
    return rows == [["t"]]


def relation_exists(relation: str) -> bool:
    return catalog(f"SELECT to_regclass({_q(relation)}) IS NOT NULL") == [["t"]]


def production_member(slug: str, roles: tuple[str, ...] = ("owner",)) -> str:
    """The email of a production person with one of `roles` in workspace `slug` (first by email)."""
    listed = ", ".join(_q(r) for r in roles)
    rows = read("SELECT u.email FROM public.memberships m JOIN public.workspaces w ON w.id = m.workspace_id "
                f"JOIN directory.users u ON u.id = m.user_id WHERE w.slug = {_q(slug)} AND m.role::text IN ({listed}) "
                "ORDER BY u.email LIMIT 1")
    if not rows:
        pytest.fail(f"production has no {roles} in {slug}")
    return rows[0][0]


# --- growth: API tokens, search, the Inbox (HARDENING-V2 3.5) --------------------------------------

def make_token(app: "Server", ws: "Workspace", email: str, scopes: list[str], name: str | None = None) -> str:
    """An API token made by `email` (signed in) in `ws` with `scopes`: its secret."""
    cookie = app.login(email)
    code, body, _ = app.call("POST", f"/api/w/{ws.slug}/tokens",
                             {"name": name or f"grader {new_id()}", "scopes": sorted(scopes)}, cookie=cookie)
    assert code in (200, 201) and isinstance(body, dict) and "secret" in body, (code, body)
    return body["secret"]


def search(app: "Server", ws: "Workspace", cookie: str, q: str, **params) -> list[dict]:
    """The hits of `GET /api/w/:ws/search` (fails the check on any other answer)."""
    import urllib.parse
    query = urllib.parse.urlencode({"q": q, **{k: str(v).lower() if isinstance(v, bool) else v for k, v in params.items()}})
    code, body, _ = app.call("GET", f"/api/w/{ws.slug}/search?{query}", cookie=cookie)
    assert code == 200 and isinstance(body, dict), (code, body)
    return body["hits"]


def inbox(ws: "Workspace", email: str) -> list[list[str]]:
    """(kind, entity, entity_id, actor email) of the person's notifications in `ws`, oldest first, read
    from the outbox table as `reader`."""
    return read("SELECT o.kind, o.entity, o.entity_id::text, coalesce(a.email, '') FROM public.notification_outbox o "
                "JOIN directory.users r ON r.id = o.recipient_id LEFT JOIN directory.users a ON a.id = o.actor_id "
                f"WHERE o.workspace_id = {_q(ws.id)}::uuid AND r.email = {_q(email)} ORDER BY o.id")


def watch(app: "Server", ws: "Workspace", email: str, project_id: str) -> None:
    code, body, _ = app.call("PUT", f"/api/w/{ws.slug}/projects/{project_id}/watch", {}, cookie=app.login(email))
    assert code in (200, 204), (code, body)
