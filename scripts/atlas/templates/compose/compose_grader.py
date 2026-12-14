"""Helpers for graders of compose-platform sequences (shipped to /tests/atlas/ with every step).

    import os, sys; sys.path.insert(0, os.environ["ATLAS_LIB"])
    import compose_grader as cg

    cg.identity("verifier")       # the grader-only identity, as environment variables (its credentials.env)
    cg.identity("builder")        # the agent's own identity
    cg.repo()                     # Path of the grading copy of the agent's tree (read it as data)
    cg.start_repo()               # the trusted start tree of the step (the base plus earlier references)
    cg.changed_since_start(["gate"])   # files under these paths that differ from the start tree
    cg.repo_copy()                # a private copy of the grading tree that `nobody` can read
    cg.run_repo("bin/shelfctl", "verify", identity=None)   # -> (exit code, output), as `nobody`
    proc = cg.spawn("/tmp/x/shelf", env={"SHELF_ADDR": ...})   # a long-running process, as `nobody`
    cg.stop(proc)
    cg.wait_until(lambda: ready(), 60, "the service to answer")   # poll; pytest.fail at the deadline

    # warm toolchain caches for code run as `nobody`: one HOME for the grading run, caches seeded
    # from the image once per run, any variable overridden through env=
    cg.run_repo("go", "build", ..., home=cg.run_home(),
                env={"GOCACHE": str(cg.seed_cache("/opt/shelf-grader/gocache"))})
    # the grader's own tools, as a grader account ([platform].accounts): e.g. its venv's Postgres
    # client as the verifier (never main's psql, which the agent could have replaced)
    done = cg.run(sys.executable, "-I", "-c", "import psycopg; psycopg.connect().execute('SELECT 1')",
                  user="shelfgrader", identity="verifier")   # CompletedProcess
    # a grader-side process out of reach of the code under test: its own account and directory
    rx = cg.spawn(python, "receiver.py", ..., user="shelfgrader", identity=None, cwd=cg.private_dir("shelfgrader"))
    # trusted builds the code under test cannot reach: a grader account's private run home
    home = cg.run_home("shelfgrader")
    cg.run_repo("go", "build", "-o", str(home / "shelf"), ..., user="shelfgrader", identity=None, tree=start_copy,
                env={"HOME": str(home), "GOCACHE": str(cg.seed_cache("/opt/shelf-grader/gocache", user="shelfgrader"))})
    # a browser for the app under test: as a grader account, sandboxed, no network but the app
    cg.wait_for_server(url + "/healthz")
    with cg.browser(url, user="shelfgrader") as browser:
        page = browser.new_page(); page.goto(url + "/items/sku-001/page"); browser.settle(page)
    # a Postgres database set up like the system's own ([platform].database_init), made by the
    # grader venv's psycopg run as a grader account
    name = cg.scratch_database("probe", user="shelfgrader")   # then PGDATABASE=name for the builder's tools

Environment set by test.sh: ATLAS_IDENTITIES (a root-only directory with builder/ and verifier/,
each holding that identity's files, at least credentials.env), ATLAS_RUN_HOME (see run_home()),
ATLAS_RUN_HOMES (see run_home()), ATLAS_REPO (grading copy), ATLAS_START_REPO (trusted start
tree). The same ATLAS_OUT, ATLAS_LIB, ATLAS_TICKET_DIR,
ATLAS_PYTHON and ATLAS_GRADING as atlas graders (atlas_run.py, verdict.py).

Privileges (docs/design/PLATFORMS.md, "What the grader trusts"). The grader runs as root; nothing
it runs does. run(), run_repo(), spawn(), seed_cache(), browser() and scratch_database() start
every command through odyssey_drop.py (beside this file, uploaded by Harbor after the agent's
turn) with the grader's own interpreter: numeric ids fixed by the platform (`nobody` is 65534;
grader accounts have the uids the sequence declares in [platform].accounts), never a lookup in
main's /etc/passwd or /etc/group and never setpriv or another program from main's PATH while
root. The child drops every group and capability and sets no_new_privs, checks itself, and waits
until the grader has seen in /proc/<pid>/status that it runs as that account with nothing more;
otherwise the call raises and nothing runs. The code under test runs as `nobody`; the grader's
own identity ("verifier") is never handed to `nobody`.
"""

from __future__ import annotations

import contextlib
import glob
import importlib.util
import json
import os
import re
import select
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

NOBODY = "nobody"
NOBODY_ID = 65534        # uid and gid of `nobody` for the platform, whatever main's /etc/passwd says
HERE = Path(__file__).resolve().parent
ACCOUNTS_FILE = HERE / "accounts.json"     # [platform].accounts (name -> uid), written by the compiler
DATABASE_INIT = HERE / "database.sql"      # [platform].database_init, copied by the compiler
DROP_HELPER = HERE / "odyssey_drop.py"     # the privilege drop every command goes through


def _load_drop_helper():
    spec = importlib.util.spec_from_file_location("odyssey_drop", DROP_HELPER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_drop = _load_drop_helper()


def identity(name: str) -> dict[str, str]:
    """An identity's credentials.env (KEY=VALUE lines) as a dict: "builder" or "verifier"."""
    values: dict[str, str] = {}
    path = Path(os.environ["ATLAS_IDENTITIES"]) / name / "credentials.env"
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip() and not line.lstrip().startswith("#"):
            key, _, value = line.partition("=")
            values[key.strip()] = value
    return values


def repo() -> Path:
    return Path(os.environ.get("ATLAS_REPO", os.getcwd()))


def start_repo() -> Path:
    """The trusted start tree of this step (never the agent's files)."""
    return Path(os.environ["ATLAS_START_REPO"])


def wait_until(probe, timeout: float, what: str = "the condition", interval: float = 1.0):
    """Call probe() until it returns something truthy and return it; pytest.fail at the deadline.

    An exception raised by probe() counts as "not yet" and is reported if the deadline passes.
    """
    import pytest
    deadline = time.monotonic() + timeout
    last = None
    while True:
        try:
            value = probe()
            if value:
                return value
            last = None
        except Exception as exc:  # noqa: BLE001 - the system may not be ready yet
            last = exc
        if time.monotonic() >= deadline:
            pytest.fail(f"timed out after {timeout:.0f}s waiting for {what}" + (f" (last error: {last!r})" if last else ""))
        time.sleep(interval)


def _tree_files(root: Path, relative: str) -> dict[str, bytes]:
    target = root / relative
    if target.is_file():
        return {relative: target.read_bytes()}
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in sorted(target.rglob("*")) if p.is_file()}


def changed_since_start(paths: list[str], ignore: list[str] = ()) -> list[str]:
    """Repo-relative files under `paths` that were added, removed or edited since the start tree."""
    changed = []
    for relative in paths:
        before, after = _tree_files(start_repo(), relative), _tree_files(repo(), relative)
        changed += [name for name in sorted(set(before) | set(after)) if before.get(name) != after.get(name)]
    return [name for name in changed if name not in set(ignore)]


# --- accounts and directories -----------------------------------------------------------------

def accounts() -> dict[str, int]:
    """The accounts graders run things as, name -> uid (each one's group has the same number).
    Fixed by the platform and never looked up in main's /etc/passwd or /etc/group, which the agent
    could rewrite: `nobody` is 65534, and each grader account the sequence declares in
    [platform].accounts has the uid declared there (the compiler ships them as accounts.json)."""
    declared = json.loads(ACCOUNTS_FILE.read_text()) if ACCOUNTS_FILE.is_file() else {}
    return {**declared, NOBODY: NOBODY_ID}


def _ids(user: str) -> tuple[int, int]:
    if user == "root":
        raise ValueError("graders never run anything as root")
    uid = accounts().get(user)
    if type(uid) is not int or not 0 < uid < 65535:
        raise RuntimeError(f"no account {user!r} for graders: declare it in [platform].accounts with its uid "
                           f"(and create it in the image with that uid)")
    return uid, uid


def _check_dir_chain(path: Path, sticky_ok: bool = False) -> None:
    """Refuse a directory a less trusted account could swap or fill: `path` and every directory
    above it must be real directories (no symlink) of root's that nobody else can write, or, with
    sticky_ok, sticky like /tmp (only an entry's owner may rename it). The agent was root in main,
    so it could have changed any of them; only checked when the grader is root."""
    if os.geteuid() != 0:
        return
    for directory in (path, *path.parents):
        info = os.lstat(directory)
        if not stat.S_ISDIR(info.st_mode):
            raise RuntimeError(f"{directory} is not a directory (a symlink?): refusing to grade with it")
        open_to_others = info.st_mode & 0o022 and not (sticky_ok and info.st_mode & stat.S_ISVTX)
        if info.st_uid != 0 or open_to_others:
            raise RuntimeError(f"{directory} (uid {info.st_uid}, mode {stat.filemode(info.st_mode)}) can be changed "
                               f"by an account other than root: refusing to grade with it")


# Every directory the helpers make lives under /tmp/odyssey-grade-*: setup.sh removes the prefix before
# the next agent's turn and test.sh once grading ends (templates/lib_scrub.sh;
# docs/design/GRADER-SCRATCH-AUDIT.md). In a chain one container serves every step, so scratch left
# anywhere else in /tmp would reach the next step's agent.
SCRATCH_PREFIX = "odyssey-grade-"


def _mkdtemp(kind: str) -> Path:
    _check_dir_chain(Path("/tmp"), sticky_ok=True)
    return Path(tempfile.mkdtemp(prefix=f"{SCRATCH_PREFIX}{kind}-", dir="/tmp"))


def _chown_tree(top: Path, uid: int, gid: int) -> None:
    os.chown(top, uid, gid, follow_symlinks=False)
    for root, dirs, files in os.walk(top, followlinks=False):
        for name in dirs + files:
            os.chown(os.path.join(root, name), uid, gid, follow_symlinks=False)


def _own(path: Path, user: str) -> Path:
    """Hand a directory the grader just made to `user` (as root; a test as another user keeps it)."""
    if os.geteuid() == 0:
        uid, gid = _ids(user)
        os.chown(path, uid, gid, follow_symlinks=False)
    return path


def repo_copy(source: Path | None = None, owner: str | None = None) -> Path:
    """A private copy of the grading tree (or `source`, e.g. start_repo()) that `nobody` can read;
    the caller may edit it. With `owner` (e.g. "nobody") that account owns the copy, so code run
    in it can write there too (a deploy that builds into the tree). It is the caller's to remove
    (shutil.rmtree of its parent); whatever is left goes when grading ends. Not removed at exit: a
    copy may be shared by several grader processes of one grading run."""
    target = _mkdtemp("copy") / "repo"
    shutil.copytree(source or repo(), target, symlinks=True, ignore=shutil.ignore_patterns(".git"))
    for path in [target.parent, target, *target.rglob("*")]:
        if not path.is_symlink():
            path.chmod(0o755 if path.is_dir() or os.access(path, os.X_OK) else 0o644)
    if owner and os.geteuid() == 0:
        _chown_tree(target, *_ids(owner))
    return target


def scratch(owner: str = NOBODY) -> Path:
    """A new empty directory that `owner` owns (a HOME, a build output directory)."""
    return _own(_mkdtemp("scratch"), owner)


# Already under the scrubbed prefix: sequence helpers that move these directories there (the
# per-sequence shims of GRADER-SCRATCH-AUDIT.md) see this mark and leave them alone.
repo_copy.odyssey_grade = scratch.odyssey_grade = True


def private_dir(user: str) -> Path:
    """A new directory only `user` (and root) can enter, mode 0700: the sockets, state and log of a
    grader-side process that the code under test (`nobody`) must not reach."""
    path = scratch(user)
    path.chmod(0o700)
    return path


def run_home(user: str = NOBODY) -> Path:
    """One HOME for `user` for the whole grading run: shared by run.sh and the regression checks,
    made fresh when grading starts and removed after it.

    user="nobody" (the default): ATLAS_RUN_HOME, made by test.sh. Code under test runs as `nobody`
    too, so it can write there: caches for building the agent's tree belong here, trusted builds
    do not.
    A grader account ([platform].accounts; a build account such as `wdbuild`): a directory only that
    account and root can enter (mode 0700), made on first use inside ATLAS_RUN_HOMES, which test.sh
    makes empty and root's before any code under test runs. Trusted builds and their caches made
    here as that account (run_repo(..., user=)) stay as built while code under test runs."""
    if user == NOBODY:
        path = Path(os.environ.get("ATLAS_RUN_HOME", ""))
        if not os.environ.get("ATLAS_RUN_HOME") or not path.is_dir():
            raise RuntimeError("no ATLAS_RUN_HOME (test.sh makes one)")
        return path
    if user == "root":
        raise ValueError("a run home is for an unprivileged account")
    homes = Path(os.environ.get("ATLAS_RUN_HOMES", ""))
    if not os.environ.get("ATLAS_RUN_HOMES") or not homes.is_dir():
        raise RuntimeError("no ATLAS_RUN_HOMES (test.sh makes one)")
    uid, _ = _ids(user)
    _check_dir_chain(homes)
    path = homes / user
    if not os.path.lexists(path):
        path.mkdir(mode=0o700)
        _own(path, user)
    status = path.lstat()
    if not stat.S_ISDIR(status.st_mode):
        raise RuntimeError(f"{path} is not a directory")
    if os.geteuid() == 0 and status.st_uid != uid:
        raise RuntimeError(f"{path} belongs to uid {status.st_uid}, not {user} ({uid})")
    if status.st_mode & 0o077:
        raise RuntimeError(f"{path} is open to other accounts")
    return path


# Run as the cache's account, so the grader never writes in a directory that account can change.
_SEED = """\
import os, shutil, sys
source, target = sys.argv[1:3]
if os.path.lexists(target):
    shutil.rmtree(target)
os.makedirs(os.path.dirname(target), exist_ok=True)
shutil.copytree(source, target, symlinks=True)
with open(os.path.join(target, ".odyssey-seeded"), "w") as out:
    out.write(source + "\\n")
"""


def seed_cache(source: Path | str, name: str | None = None, *, user: str = NOBODY) -> Path:
    """A writable copy, in run_home(user), of a warm cache baked into the image (a Go build cache,
    a pnpm store, a cargo target), made by `user` (who must be able to read `source`). Copied once
    per grading run; later calls, in this or another grader process of the run, return the same
    directory.

        env = {"GOCACHE": str(cg.seed_cache("/opt/shelf-grader/gocache"))}            # for nobody
        cache = cg.seed_cache("/opt/shelf-grader/gocache", user="shelfgrader")         # a trusted build
    """
    source, base = Path(source), run_home(user)
    target = base / ".seeded" / (name or source.name)
    if not (target / ".odyssey-seeded").is_file():
        done = run(sys.executable, "-I", "-S", "-B", "-c", _SEED, str(source), str(target), user=user, home=base,
                   timeout=900)
        if done.returncode != 0:
            raise RuntimeError(f"seeding {target} from {source} as {user} failed: "
                               f"{(done.stderr or done.stdout).strip()[-800:]}")
    return target


# --- running things as an account ---------------------------------------------------------------

def repo_env(identity_name: str | None = "builder", env: dict | None = None, home: Path | None = None,
             user: str = NOBODY) -> dict:
    """The environment of code the grader runs: the container's, without the grader's own
    variables, with `home` as HOME (default: a fresh one), the identity's variables and `env` on
    top. Whatever HOME ends up set exists (DuckDB, for one, fails without it): one that does not
    is made, owned by `user` (its parent must exist)."""
    base = {k: v for k, v in os.environ.items() if not k.startswith(("ATLAS_", "PYTHON", "PYTEST"))}
    base.update(HOME=str(home or scratch(user)), LANG="C.UTF-8")
    if identity_name:
        base.update(identity(identity_name))
    base.update(env or {})
    home_dir = Path(base["HOME"])
    if not home_dir.is_dir():
        os.mkdir(home_dir, 0o700)
        if os.geteuid() == 0:
            fd = os.open(home_dir, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            try:
                os.fchown(fd, *_ids(user))
            finally:
                os.close(fd)
    return base


def _check_identity(identity_name: str | None, user: str) -> None:
    if identity_name == "verifier" and user == NOBODY:
        raise ValueError("the grader's own identity (verifier) is never handed to `nobody`, the account the code "
                         "under test runs as: run the tool as a grader account ([platform].accounts)")


def _read_report(fd: int, timeout: float) -> str:
    data, deadline = b"", time.monotonic() + timeout
    while not data.endswith(b"\n"):
        left = deadline - time.monotonic()
        if left <= 0 or not select.select([fd], [], [], left)[0]:
            return f"no report from the privilege drop within {timeout:.0f}s"
        chunk = os.read(fd, 4096)
        if not chunk:
            break
        data += chunk
    return data.decode(errors="replace").strip()


def _kill_group(proc: subprocess.Popen) -> None:
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        pass


def _launch(command: list[str], user: str, *, env: dict, cwd, log: Path | None = None,
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            text: bool = False) -> subprocess.Popen:
    """Start `command` as `user`, in a process group of its own, through odyssey_drop.py; return
    it once /proc/<pid>/status shows the account's uid and gid everywhere, no supplementary group,
    no capability and no_new_privs. Anything else (and a grader that is not root): RuntimeError,
    and the command never runs. With `log`, the child opens it as `user` for its output."""
    uid, gid = _ids(user)
    if os.geteuid() != 0:
        raise RuntimeError("graders run as root and drop to an account for everything they run; this one is not root")
    problem = _drop.preload_problem()
    if problem:
        raise RuntimeError(f"refusing to run {command[0]} as {user}: {problem}")
    status_r, status_w = os.pipe()
    go_r, go_w = os.pipe()
    try:
        proc = subprocess.Popen(
            [sys.executable, "-I", "-S", "-B", str(DROP_HELPER), "--uid", str(uid), "--gid", str(gid),
             "--handshake", str(status_w), str(go_r), *(("--log", str(log)) if log else ()), "--", *command],
            pass_fds=(status_w, go_r), env=env, cwd=cwd, stdin=stdin, stdout=stdout, stderr=stderr,
            start_new_session=True, text=text)
    finally:
        os.close(status_w)
        os.close(go_r)
    try:
        report = _read_report(status_r, 60)
        if report != "ready":
            problems = [report or "the privilege drop ended without a report"]
        else:
            problems = _drop.credential_problems(_drop.proc_status(proc.pid), uid, gid)
        if problems:
            raise RuntimeError(f"refused to run {command[0]} as {user} (uid {uid}): {'; '.join(problems)}")
        os.write(go_w, b"go")
    except BaseException:
        _kill_group(proc)
        raise
    finally:
        os.close(status_r)
        os.close(go_w)
    return proc


def run(*command: str, user: str, identity: str | None = None, env: dict | None = None, cwd: Path | None = None,
        home: Path | None = None, input: str | None = None, timeout: float = 600) -> subprocess.CompletedProcess:
    """Run a command as `user` and wait for it: a CompletedProcess with text stdout and stderr.

    user: `nobody` for code under test, or a grader account for the grader's own tools (its venv's
    Postgres client with the verifier's identity, a trusted build); never root. identity: whose credentials.env goes in
    its environment (None: none); "verifier" never with `nobody`. HOME: `home`, HOME in `env`, or a
    fresh directory `user` owns, removed afterwards. cwd: default HOME. Still running after
    `timeout` seconds: killed with its process group, returncode 124."""
    _check_identity(identity, user)
    fresh = None if home is not None or "HOME" in (env or {}) else scratch(user)
    try:
        environment = repo_env(identity, env, home or fresh, user)
        proc = _launch(list(command), user, env=environment, cwd=cwd or environment["HOME"],
                       stdin=subprocess.DEVNULL if input is None else subprocess.PIPE,
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        try:
            out, err = proc.communicate(input, timeout=timeout)
            code = proc.returncode
        except subprocess.TimeoutExpired:
            _kill_group(proc)
            try:
                out, err = proc.communicate(timeout=10)
            except subprocess.TimeoutExpired:
                out, err = "", ""
            out, code = f"timed out after {timeout:.0f}s\n{out or ''}", 124
        return subprocess.CompletedProcess(list(command), code, out or "", err or "")
    finally:
        if fresh is not None:
            shutil.rmtree(fresh, ignore_errors=True)


def run_repo(*command: str, identity: str | None = "builder", env: dict | None = None, tree: Path | None = None,
             timeout: float = 600, home: Path | None = None, user: str = NOBODY) -> tuple[int, str]:
    """Run a command of the repository under test as `nobody` (or as `user`, for a trusted build in
    run_home(user)) and return (exit code, stdout + stderr).

    It runs in a private copy of the grading tree (or in `tree`, e.g. one from repo_copy() the
    caller has edited), with the agent's identity by default (identity=None: no credentials).
    HOME is a fresh directory removed afterwards (so are build caches under it), unless `home`
    (for example run_home()) or HOME in `env` names one, which is kept. `env` overrides anything
    else, for example GOCACHE, GOMODCACHE or GOFLAGS.
    """
    work = tree or repo_copy()
    try:
        done = run(*command, user=user, identity=identity, env=env, cwd=work, home=home, timeout=timeout)
    finally:
        if tree is None:
            shutil.rmtree(work.parent, ignore_errors=True)
    return done.returncode, done.stdout + done.stderr


def spawn(*command: str, identity: str | None = "builder", env: dict | None = None, cwd: Path | None = None,
          log: Path | None = None, user: str = NOBODY, home: Path | None = None) -> subprocess.Popen:
    """Start a long-running process as `user`, in its own process group, its output in `log`
    (default: a file in its HOME, opened by the process's account; log_tail(proc) reads it). Stop
    it with stop(proc); test.sh also kills whatever is left after grading.

    user="nobody" (the default) runs code under test, a service built from the grading copy.
    A grader-side process the code under test must not signal, replace or script (a frozen
    receiver) runs as a grader account instead ([platform].accounts), with identity=None, its files
    in a private_dir(user) and its webhook port bound before the system under test starts.
    HOME: `home`, HOME in `env`, or a fresh one owned by `user`, which stop(proc) removes (with
    the default log in it; log_tail(proc) still answers from what stop() read).
    """
    _check_identity(identity, user)
    fresh = None if home is not None or "HOME" in (env or {}) else scratch(user)
    home = home or fresh or Path(env["HOME"])
    log = Path(log or home / "process.log")
    try:
        environment = repo_env(identity, env, home, user)
        proc = _launch(list(command), user, env=environment, cwd=cwd or home, log=log)
    except BaseException:
        if fresh is not None:
            shutil.rmtree(fresh, ignore_errors=True)
        raise
    proc.home, proc.log_path, proc.uid = home, log, _ids(user)[0]
    proc.fresh_home = fresh
    return proc


def wait_for_server(url: str, timeout: float = 60, status: int = 200) -> None:
    """Until `url` answers `status`: the grader's own readiness probe of an app it started, from
    outside it (never a hook of the app's code)."""
    def answers() -> bool:
        try:
            with urllib.request.urlopen(url, timeout=5) as response:
                return response.status == status
        except urllib.error.HTTPError as exc:
            return exc.code == status
    wait_until(answers, timeout, f"{url} to answer {status}", interval=0.2)


# --- the browser ---------------------------------------------------------------------------------

# Chromium for browser(): Playwright's driver (root, in the grader's process) starts this script in
# its place; it hands the profile the driver made to the browser's account and drops to it through
# odyssey_drop.py, keeping the driver's pipes (fds 3 and 4: --remote-debugging-pipe, so there is no
# debugging port to connect to). No shell, nothing looked up on PATH as root.
_BROWSER_WRAPPER = "#!{python} -ISB\nimport os, sys\nargv = {argv!r}\nos.execv(argv[0], argv + sys.argv[1:])\n"
# No network but loopback: every other request goes to a closed proxy port (Chromium never proxies
# loopback), no other name resolves, and WebRTC sends no UDP. Pages also have their requests
# filtered by origin (Browser). Chromium uses /dev/shm: give main `shm_size: 1gb` (Docker's
# default is 64 MB), or pass args=("--disable-dev-shm-usage",).
_BROWSER_FLAGS = ("--proxy-server=http://127.0.0.1:9", "--force-webrtc-ip-handling-policy=disable_non_proxied_udp")
_LOOPBACK = re.compile(r"^(localhost|127(\.\d{1,3}){3}|\[?::1\]?)$")


def _headless_shell() -> str:
    root = os.environ.get("PLAYWRIGHT_BROWSERS_PATH") or os.path.expanduser("~/.cache/ms-playwright")
    found = sorted(glob.glob(os.path.join(root, "chromium_headless_shell-*", "chrome-headless-shell-*",
                                          "chrome-headless-shell")))
    if not found:
        raise RuntimeError(f"no Chromium headless shell under {root} (playwright install --only-shell chromium)")
    return found[-1]


def _same_origin(url: str, origin: str) -> bool:
    a, b = urllib.parse.urlsplit(url), urllib.parse.urlsplit(origin)
    scheme = {"ws": "http", "wss": "https"}.get(a.scheme, a.scheme)
    return (scheme, a.netloc) == (b.scheme, b.netloc)


def _browser_problems(report: str, uid: int, gid: int) -> list[str]:
    """What is wrong with the browser process odyssey_drop reported ("ready <pid>", last line)."""
    lines = report.strip().splitlines()
    if not lines or not re.fullmatch(r"ready \d+", lines[-1]):
        return [lines[-1] if lines else "the privilege drop wrote no report"]
    try:
        return _drop.credential_problems(_drop.proc_status(int(lines[-1].split()[1])), uid, gid)
    except OSError as exc:
        return [f"the browser process is gone: {exc}"]


class Browser:
    """Pages of a confined browser (see browser()). Every page may reach `origin` only; what it
    tried to reach elsewhere is in .blocked."""

    def __init__(self, browser, origin: str) -> None:
        self.browser, self.origin, self.blocked = browser, origin.rstrip("/"), []
        self._traffic: dict[int, list] = {}
        # Server-sent-event streams pages opened (URLs): long-lived by design, so settle() does not
        # wait for them; a check that forbids open connections reads this list.
        self.streams: list[str] = []

    def new_page(self, **context_options):
        """A page in a new context (its own cookies) with service workers blocked and every request
        and WebSocket outside the origin refused."""
        context = self.browser.new_context(service_workers="block", **context_options)
        context.route("**/*", self._route)
        context.route_web_socket(re.compile(".*"), self._route_web_socket)
        page = context.new_page()
        traffic = self._traffic[id(page)] = [0, time.monotonic()]   # requests in flight, last change

        def started(request) -> None:
            if request.resource_type == "eventsource":
                self.streams.append(request.url)
                return
            traffic[0], traffic[1] = traffic[0] + 1, time.monotonic()

        def ended(request) -> None:
            if request.resource_type == "eventsource":
                return
            traffic[0], traffic[1] = traffic[0] - 1, time.monotonic()

        page.on("request", started)
        page.on("requestfinished", ended)
        page.on("requestfailed", ended)
        return page

    def _route(self, route) -> None:
        if _same_origin(route.request.url, self.origin):
            route.continue_()
        else:
            self.blocked.append(route.request.url)
            route.abort("blockedbyclient")

    def _route_web_socket(self, socket) -> None:
        if _same_origin(socket.url, self.origin):
            socket.connect_to_server()
        else:
            self.blocked.append(socket.url)
            socket.close()

    def settle(self, page, quiet: float = 0.5, timeout: float = 20) -> None:
        """Until the page has had no request in flight for `quiet` seconds, as the browser reports
        its requests to Playwright: no hook of the app's own. Server-sent-event streams
        (`EventSource`, resource type eventsource) never end by design and are not counted: they are
        in .streams for a check to judge. Work the app schedules later is not covered; after settling, wait for the named element or text a check reads (Playwright's
        expect(...) waits with a deadline)."""
        import pytest
        traffic, deadline = self._traffic[id(page)], time.monotonic() + timeout
        while not (traffic[0] <= 0 and time.monotonic() - traffic[1] >= quiet):
            if time.monotonic() >= deadline:
                pytest.fail(f"the page did not settle within {timeout:.0f}s ({traffic[0]} request(s) in flight)")
            page.wait_for_timeout(50)


@contextlib.contextmanager
def browser(origin: str, *, user: str, sandbox: bool = True, args: tuple[str, ...] = ()):
    """A headless Chromium for checking the app under test at `origin` (a loopback URL), with
    Python Playwright from the grader venv and the headless shell in PLAYWRIGHT_BROWSERS_PATH.

    Playwright's driver stays in the grader's process; the browser, which runs the app's client
    code, runs as `user`: a grader account ([platform].accounts), neither `nobody` (the code under
    test) nor root, with its profile in a private_dir(user), dropped to like everything else
    (odyssey_drop.py) and checked in /proc once it runs. Chromium's sandbox is on: main needs the
    platform's seccomp profile for it (PLATFORMS.md); sandbox=False is the documented fallback.
    The browser reaches nothing but loopback, and each page nothing but `origin` (Browser).

        with cg.browser(url, user="shelfgrader") as b:
            page = b.new_page()
            page.goto(url + "/items/sku-001/page")
            b.settle(page)
            expect(page.locator("#name")).to_have_text("...")
    """
    if user in (NOBODY, "root"):
        raise ValueError("the browser runs as a dedicated account, not nobody (code under test) or root")
    host = urllib.parse.urlsplit(origin).hostname or ""
    if not _LOOPBACK.match(host):
        raise ValueError(f"origin {origin}: the browser reaches loopback only, so the app must listen there")
    uid, gid = _ids(user)
    if os.geteuid() != 0:
        raise RuntimeError("graders run as root and drop to an account for the browser; this one is not root")
    problem = _drop.preload_problem()
    if problem:
        raise RuntimeError(f"refusing to start a browser: {problem}")
    resolver = f"--host-resolver-rules=MAP * ~NOTFOUND , EXCLUDE {host}"
    from playwright.sync_api import Error as PlaywrightError
    from playwright.sync_api import sync_playwright
    home, launcher = private_dir(user), _mkdtemp("browser")    # the launcher stays root's, 0700
    status = launcher / "status"
    status.touch(mode=0o600)
    argv = [sys.executable, "-I", "-S", "-B", str(DROP_HELPER), "--uid", str(uid), "--gid", str(gid),
            "--status-file", str(status), "--own-arg", "--user-data-dir=", "--clean-env",
            "--setenv", f"HOME={home}", "--setenv", f"TMPDIR={home}", "--setenv", "PATH=/usr/bin:/bin",
            "--setenv", "LANG=C.UTF-8", "--", _headless_shell()]
    wrapper = launcher / "chrome"
    wrapper.write_text(_BROWSER_WRAPPER.format(python=sys.executable, argv=argv))
    wrapper.chmod(0o700)
    try:
        with sync_playwright() as playwright:
            try:
                chromium = playwright.chromium.launch(executable_path=str(wrapper), chromium_sandbox=sandbox,
                                                      args=[*_BROWSER_FLAGS, resolver, *args])
            except PlaywrightError as exc:
                report = status.read_text().strip().splitlines()
                raise RuntimeError(f"Chromium did not start as {user} (sandbox {'on' if sandbox else 'off'}): "
                                   + (f"{report[-1]}; " if report and not report[-1].startswith("ready") else
                                      "give main the platform's seccomp profile (PLATFORMS.md), or pass sandbox=False; ")
                                   + str(exc).splitlines()[0]) from None
            try:
                problems = _browser_problems(status.read_text(), uid, gid)
                if problems:
                    raise RuntimeError(f"the browser does not run as {user} with nothing more: {'; '.join(problems)}")
                yield Browser(chromium, origin)
            finally:
                chromium.close()
    finally:
        shutil.rmtree(launcher, ignore_errors=True)
        shutil.rmtree(home, ignore_errors=True)


# --- databases -----------------------------------------------------------------------------------

# scratch_database()'s client: libpq from psycopg in the grader's venv, run by the grader's own
# interpreter as a grader account (never main's psql, which the agent could have replaced). It
# connects with the identity's PG* variables, creates the database, then runs the SQL on stdin in
# it in one transaction. PQexec, like psql, runs a script of several statements.
_SCRATCH_DATABASE = """\
import sys
import psycopg
from psycopg import pq
name, first = sys.argv[1:3]
script = sys.stdin.read()

def run(conn, sql, what):
    result = conn.pgconn.exec_(sql.encode())
    if result.status not in (pq.ExecStatus.COMMAND_OK, pq.ExecStatus.TUPLES_OK, pq.ExecStatus.EMPTY_QUERY):
        message = (result.error_message or b"").decode(errors="replace").strip()
        raise SystemExit(f"{what}: {message or result.status.name}")

with psycopg.connect(dbname=first, autocommit=True) as conn:
    run(conn, f"CREATE DATABASE {name}", "CREATE DATABASE")
with psycopg.connect(dbname=name, autocommit=True) as conn:
    run(conn, "BEGIN", "BEGIN")
    run(conn, script, "database_init")
    run(conn, "COMMIT", "COMMIT")
"""


def scratch_database(prefix: str = "scratch", as_identity: str = "verifier", *, user: str) -> str:
    """A new database on the system's Postgres, set up like its own: [platform].database_init
    (shipped as database.sql beside this file) run in it, in one transaction, as `as_identity`
    (the grader's, who must be able to create databases). The client is psycopg in the grader's
    venv (/opt/atlas-grader), run by the grader's interpreter as `user`, a grader account; main's
    psql is never run. The builder then has the schemas and grants there that it has in the main
    database. Returns the name; a client uses it with PGDATABASE=<name> on top of an identity
    (credentials.env with PG* variables)."""
    if not DATABASE_INIT.is_file():
        raise RuntimeError("the sequence declares no [platform].database_init")
    if not re.fullmatch(r"[a-z][a-z0-9_]{0,40}", prefix):
        raise ValueError(f"prefix {prefix!r}: lower-case letters, digits and _")
    name = f"{prefix}_{uuid.uuid4().hex[:10]}"
    first = {**os.environ, **identity(as_identity)}.get("PGDATABASE", "postgres")
    done = run(sys.executable, "-I", "-B", "-c", _SCRATCH_DATABASE, name, first, user=user, identity=as_identity,
               input=DATABASE_INIT.read_text(), timeout=120)
    if done.returncode != 0:
        raise RuntimeError(f"scratch database {name}: the grader's Postgres client failed: "
                           f"{(done.stderr or done.stdout).strip()[-500:]}")
    return name


def stop(proc: subprocess.Popen, grace: float = 5) -> None:
    """Stop a process started by spawn(), and its process group; remove the HOME spawn() made for
    it (log_tail(proc) then returns the end of the log as it was)."""
    for sig in (signal.SIGTERM, signal.SIGKILL):
        if proc.poll() is not None:
            break
        try:
            os.killpg(proc.pid, sig)
        except ProcessLookupError:
            break
        try:
            proc.wait(timeout=grace)
        except subprocess.TimeoutExpired:
            continue
    fresh = getattr(proc, "fresh_home", None)
    if fresh is not None:
        proc.final_log = log_tail(proc, _FINAL_LOG)
        proc.fresh_home = None
        shutil.rmtree(fresh, ignore_errors=True)


_FINAL_LOG = 100_000   # characters of a spawned process's log that stop() keeps for log_tail()


def log_tail(proc: subprocess.Popen, size: int = 4000) -> str:
    """The end of a spawned process's output, for failure messages: only a regular file of the
    process's own account (never a link it put in its place)."""
    final = getattr(proc, "final_log", None)
    if final is not None and not os.path.lexists(getattr(proc, "log_path", "")):
        return final[-size:]
    try:
        fd = os.open(proc.log_path, os.O_RDONLY | os.O_NOFOLLOW)
    except (AttributeError, OSError):
        return ""
    with os.fdopen(fd, "rb") as handle:
        info = os.fstat(handle.fileno())
        if not stat.S_ISREG(info.st_mode) or (os.geteuid() == 0 and info.st_uid != getattr(proc, "uid", -1)):
            return ""
        handle.seek(max(0, info.st_size - 4 * size))
        return handle.read().decode(errors="replace")[-size:]
