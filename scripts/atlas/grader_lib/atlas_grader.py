"""Helpers for atlas-commerce ticket graders (shipped to /tests/atlas/ with every step).

    import os, sys; sys.path.insert(0, os.environ["ATLAS_LIB"])
    import atlas_grader as ag

    ag.client("sqs")                  # the builder identity (ProvisioningOperator), like the agent
    ag.client("sqs", verifier=True)   # the grader-only identity: not restricted by deny-guard
    ag.repo()                         # Path of the grading copy of the agent's /app (read it as data)
    ag.code_sha256(ag.package_dir(ag.repo() / "services/x"))   # what deploy/support.py would upload

Environment set by test.sh: ATLAS_VERIFIER_PROFILE (profile of the grader-only key in
AWS_SHARED_CREDENTIALS_FILE), ATLAS_REPO (grading copy), ATLAS_START_REPO (the trusted start tree
of the step: the base plus the references of earlier tickets), AWS_ENDPOINT_URL, AWS_DEFAULT_REGION.

Helpers for chain sequences (SPEC section 12), all optional:

    ag.wait_until(lambda: rows(), 60, "the entry to be posted")   # poll; pytest.fail at the deadline
    ag.run_tool("ledgerctl", "verify")       # -> (exit code, output): the repository's own tool, run as
                                             #    `nobody` on a private copy of the grading tree, no AWS keys
    ag.run_as_nobody(["python3", "-B", "tools/x.py"], cwd=tree, env=env, timeout=120)   # -> (exit code, output)
    ag.start_as_nobody(["python3", "-B", "bin/x"], cwd=tree, env=env)   # a Popen, in its own process group
    ag.repo_copy()                        # a private, world-readable copy of the grading tree to mutate
    ag.changed_since_start(["bin", "gate"])  # files under these paths that differ from the start tree
    ag.package_service(ag.repo(), "services/poster", shared=("common",))   # support.package_service
    ag.function_code_matches("ll-poster", zip_bytes)             # deployed CodeSha256 == the package
    ag.api_url("LedgerAPI", "prod", "/captures")                 # the stage URL of a REST API, by name

Privileges (docs/design/PLATFORMS.md, "Privileges: what the grader trusts"). The grader runs as
root; the repository's code never does. run_tool(), run_repo(), run_as_nobody() and
start_as_nobody() start every command through odyssey_drop.py (beside this file, uploaded by
Harbor after the agent's turn), run by the grader's own interpreter (`python -I -S -B`). It drops
to `nobody` as the fixed numbers 65534:65534 (never a lookup in main's /etc/passwd or /etc/group,
never setpriv or another program from main's PATH while root), drops every group and capability,
sets no_new_privs, checks itself and waits until the grader has seen in /proc/<pid>/status that it
runs as 65534 with nothing more. Otherwise (and when the grader is not root, or
/etc/ld.so.preload exists) the call raises RuntimeError and the command never runs.
"""

from __future__ import annotations

import base64
import hashlib
import importlib.util
import io
import os
import select
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import zipfile
from pathlib import Path

import boto3
from botocore.config import Config

ENDPOINT = os.environ.get("AWS_ENDPOINT_URL", "http://localstack:4566")
REGION = os.environ.get("AWS_DEFAULT_REGION", "us-east-1")
CONFIG = Config(region_name=REGION, retries={"max_attempts": 3, "mode": "standard"},
                read_timeout=90, connect_timeout=10)

HERE = Path(__file__).resolve().parent
DROP_HELPER = HERE / "odyssey_drop.py"   # the platform's privilege drop, shipped beside this file
NOBODY_ID = 65534        # uid and gid of `nobody` for the platform, whatever main's /etc/passwd says
# The command's environment is the caller's; these would load a library into the drop helper
# itself while it is still root.
_LOADER_VARIABLES = ("LD_PRELOAD", "LD_AUDIT", "LD_LIBRARY_PATH")


def client(service: str, *, verifier: bool = False):
    profile = os.environ["ATLAS_VERIFIER_PROFILE"] if verifier else None
    session = boto3.Session(profile_name=profile, region_name=REGION)
    return session.client(service, endpoint_url=ENDPOINT, config=CONFIG)


def repo() -> Path:
    return Path(os.environ.get("ATLAS_REPO", os.getcwd()))


# Byte-for-byte the packaging rule of the base tree's deploy/support.py (trusted copy: the
# grader never runs the agent's deploy code).
def _zip(entries: list[tuple[str, bytes]]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in sorted(entries):
            info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.external_attr = 0o644 << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, data, compresslevel=9)
    return buffer.getvalue()


def _packaged(path: Path, root: Path) -> bool:
    parts = path.relative_to(root).parts
    return (path.is_file() and not any(p.startswith(".") or p == "__pycache__" for p in parts)
            and path.suffix != ".pyc")


def package_dir(directory: Path) -> bytes:
    directory = Path(directory)
    files = [p for p in directory.rglob("*") if _packaged(p, directory)]
    return _zip([(p.relative_to(directory).as_posix(), p.read_bytes()) for p in files])


def package_files(*paths: Path) -> bytes:
    return _zip([(Path(p).name, Path(p).read_bytes()) for p in paths])


def code_sha256(zip_bytes: bytes) -> str:
    """Lambda's CodeSha256 of a deployment package: base64 of its SHA-256."""
    return base64.b64encode(hashlib.sha256(zip_bytes).digest()).decode()


def drain(sqs, url: str, rounds: int = 5) -> int:
    """Delete whatever is visible in a queue now."""
    removed = 0
    for _ in range(rounds):
        messages = sqs.receive_message(QueueUrl=url, MaxNumberOfMessages=10, WaitTimeSeconds=0).get("Messages", [])
        if not messages:
            break
        sqs.delete_message_batch(QueueUrl=url, Entries=[
            {"Id": str(i), "ReceiptHandle": m["ReceiptHandle"]} for i, m in enumerate(messages)])
        removed += len(messages)
    return removed


# --- helpers for chain sequences --------------------------------------------------------------------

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
        except Exception as exc:  # noqa: BLE001 - the platform may not be ready yet
            last = exc
        if time.monotonic() >= deadline:
            pytest.fail(f"timed out after {timeout:.0f}s waiting for {what}" + (f" (last error: {last!r})" if last else ""))
        time.sleep(interval)


def start_repo() -> Path:
    """The trusted start tree of this step (never the agent's files)."""
    return Path(os.environ["ATLAS_START_REPO"])


def _tree_files(root: Path, relative: str) -> dict[str, bytes]:
    target = root / relative
    if target.is_file():
        return {relative: target.read_bytes()}
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in sorted(target.rglob("*"))
            if p.is_file() and "__pycache__" not in p.parts and p.suffix != ".pyc"}


def changed_since_start(paths: list[str], ignore: list[str] = ()) -> list[str]:
    """Repo-relative files under `paths` that were added, removed or edited since the start tree."""
    changed = []
    for relative in paths:
        before, after = _tree_files(start_repo(), relative), _tree_files(repo(), relative)
        changed += [name for name in sorted(set(before) | set(after)) if before.get(name) != after.get(name)]
    return [name for name in changed if name not in set(ignore)]


# Every directory a grader helper makes lives under /tmp/odyssey-grade-*: setup.sh removes the prefix
# before the next agent's turn and test.sh once grading ends (templates/lib_scrub.sh;
# docs/design/GRADER-SCRATCH-AUDIT.md). In a chain one container serves every step, so scratch left
# anywhere else in /tmp would reach the next step's agent.
SCRATCH_PREFIX = "odyssey-grade-"


def repo_copy(source: Path | None = None) -> Path:
    """A private copy of the grading tree (or `source`) that `nobody` can read; the caller may edit it.
    It lives in /tmp/odyssey-grade-copy-*/repo and is the caller's to remove (shutil.rmtree of its
    parent); whatever is left goes when grading ends. Not removed at exit: a copy may be shared by
    several grader processes of one grading run."""
    target = Path(tempfile.mkdtemp(prefix=SCRATCH_PREFIX + "copy-", dir="/tmp")) / "repo"
    shutil.copytree(source or repo(), target, symlinks=True,
                    ignore=shutil.ignore_patterns(".git", "__pycache__", "*.pyc"))
    for path in [target.parent, target, *target.rglob("*")]:
        path.chmod(0o755 if path.is_dir() or os.access(path, os.X_OK) else 0o644)
    return target


# Already under the scrubbed prefix: sequence helpers that move repo_copy()'s directories there
# (the per-sequence shims of GRADER-SCRATCH-AUDIT.md) see this mark and leave it alone.
repo_copy.odyssey_grade = True


def run_tool(tool: str, *args: str, tree: Path | None = None, timeout: float = 120) -> tuple[int, str]:
    """Run the repository's command-line tool (`bin/<tool> <args>`) and return (exit code, output).

    The agent's code never runs in the grader's process or with its keys: it runs in a subprocess
    as the unprivileged user `nobody`, on a private copy of the grading tree (or on `tree`, a copy
    from repo_copy() that the caller has edited), with a minimal environment and no AWS credentials.
    A copy it made itself is removed afterwards; `tree` stays the caller's.
    """
    work = tree or repo_copy()
    env = {"PATH": "/opt/venv/bin:/usr/local/bin:/usr/bin:/bin", "HOME": "/tmp", "LANG": "C.UTF-8",
           "PYTHONDONTWRITEBYTECODE": "1", "AWS_EC2_METADATA_DISABLED": "true"}
    try:
        return run_as_nobody(["python3", "-B", f"bin/{tool}", *args], cwd=work, env=env, timeout=timeout)
    finally:
        if tree is None:
            shutil.rmtree(work.parent, ignore_errors=True)


# --- running the repository's code as `nobody` --------------------------------------------------------

def _drop():
    """odyssey_drop.py as a module (its checks of a /proc/<pid>/status), loaded on first use."""
    module = globals().get("_drop_module")
    if module is None:
        if not DROP_HELPER.is_file():
            raise RuntimeError(f"{DROP_HELPER} is missing: graders run nothing without the platform's privilege drop")
        spec = importlib.util.spec_from_file_location("odyssey_drop", DROP_HELPER)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        globals()["_drop_module"] = module
    return module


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


def _launch(command: list[str], *, env: dict, cwd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL, text: bool = False) -> subprocess.Popen:
    """Start `command` as `nobody` (65534:65534), in a process group of its own, through
    odyssey_drop.py; return it once /proc/<pid>/status shows 65534 for every uid and gid, no
    supplementary group, no capability and no_new_privs. Anything else (and a grader that is not
    root): RuntimeError, and the command never runs. The same as compose_grader._launch."""
    if os.geteuid() != 0:
        raise RuntimeError("graders run as root and drop to `nobody` for the repository's code; this one is not root")
    loader = [key for key in _LOADER_VARIABLES if key in env]
    if loader:
        raise ValueError(f"refusing to start the privilege drop with {', '.join(loader)} in its environment")
    drop = _drop()
    problem = drop.preload_problem()
    if problem:
        raise RuntimeError(f"refusing to run {command[0]} as nobody: {problem}")
    uid = gid = NOBODY_ID
    status_r, status_w = os.pipe()
    go_r, go_w = os.pipe()
    try:
        proc = subprocess.Popen(
            [sys.executable, "-I", "-S", "-B", str(DROP_HELPER), "--uid", str(uid), "--gid", str(gid),
             "--handshake", str(status_w), str(go_r), "--", *command],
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
            problems = drop.credential_problems(drop.proc_status(proc.pid), uid, gid)
        if problems:
            raise RuntimeError(f"refused to run {command[0]} as nobody (uid {uid}): {'; '.join(problems)}")
        os.write(go_w, b"go")
    except BaseException:
        _kill_group(proc)
        raise
    finally:
        os.close(status_r)
        os.close(go_w)
    return proc


def run_as_nobody(command: list[str], *, cwd, env: dict, timeout: float) -> tuple[int, str]:
    """Run `command` (found on env's PATH) as `nobody` in `cwd`, with exactly `env`, and wait for
    it: (exit code, stdout + stderr). Still running after `timeout` seconds: killed with its
    process group, (124, "timed out after ...")."""
    proc = _launch(list(command), env=env, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        out, err = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        _kill_group(proc)
        try:
            out, err = proc.communicate(timeout=10)
        except (subprocess.TimeoutExpired, ValueError):
            out, err = "", ""
        return 124, f"timed out after {timeout:.0f}s\n{out or ''}{err or ''}"
    return proc.returncode, (out or "") + (err or "")


def start_as_nobody(command: list[str], *, cwd, env: dict, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                    text: bool = True) -> subprocess.Popen:
    """Start `command` as `nobody` in `cwd`, with exactly `env`, in a process group of its own, and
    return at once (os.killpg(proc.pid, ...) reaches everything it starts)."""
    return _launch(list(command), env=env, cwd=cwd, stdout=stdout, stderr=stderr, text=text)


def package_service(root: Path, service: str, shared: tuple[str, ...] = ()) -> bytes:
    """Byte-for-byte the chain repositories' support.package_service: the service directory's files
    at the top of the zip, plus each shared directory under its own name."""
    root = Path(root)
    directory = root / service
    entries = [(p.relative_to(directory).as_posix(), p.read_bytes())
               for p in directory.rglob("*") if _packaged(p, directory)]
    for name in shared:
        base = root / name
        entries += [(p.relative_to(root).as_posix(), p.read_bytes()) for p in base.rglob("*") if _packaged(p, root)]
    return _zip(entries)


def function_code_matches(function: str, zip_bytes: bytes) -> bool:
    """True when the deployed function's CodeSha256 is that of `zip_bytes`."""
    deployed = client("lambda", verifier=True).get_function_configuration(FunctionName=function)["CodeSha256"]
    return deployed == code_sha256(zip_bytes)


def rest_api_id(name: str) -> str:
    """The id of the REST API called `name` (never `items[0]`: other APIs may exist)."""
    import pytest
    apis = [a for a in client("apigateway", verifier=True).get_rest_apis(limit=500).get("items", []) if a.get("name") == name]
    if len(apis) != 1:
        pytest.fail(f"expected exactly one REST API named {name}, found {len(apis)}")
    return apis[0]["id"]


def api_url(name: str, stage: str, path: str) -> str:
    """URL of `path` on a stage of the REST API called `name` (no credentials needed to call it)."""
    return f"{ENDPOINT}/restapis/{rest_api_id(name)}/{stage}/_user_request_/{path.lstrip('/')}"


def builder_environment() -> dict:
    """The agent's own identity (the `default` profile of the step's credentials): the builder key,
    and only that, for running repository code that has to reach the platform."""
    import configparser
    parser = configparser.ConfigParser()
    parser.read(os.environ["AWS_SHARED_CREDENTIALS_FILE"])
    section = parser["default"]
    return {"AWS_ACCESS_KEY_ID": section["aws_access_key_id"], "AWS_SECRET_ACCESS_KEY": section["aws_secret_access_key"],
            "AWS_ENDPOINT_URL": ENDPOINT, "AWS_DEFAULT_REGION": REGION, "AWS_CONFIG_FILE": "/dev/null"}


def run_repo(*command: str, tree: Path | None = None, timeout: float = 600) -> tuple[int, str]:
    """Run a command of the repository under test against the platform, with exactly the agent's
    rights: `python3 -B <command...>` (e.g. "deploy/deploy.py", "--all"; or "bin/<tool>", "sub")
    as `nobody`, on a private copy of the grading tree (or on `tree`), with the builder key and no
    other credential. Returns (exit code, stdout + stderr).

    Typical use: after the outcome checks, `run_repo("deploy/deploy.py", "--all")` and check again
    that the repository itself produces the end state (a change made by hand would be undone).
    """
    work = tree or repo_copy()
    env = {"PATH": "/opt/venv/bin:/usr/local/bin:/usr/bin:/bin", "HOME": "/tmp", "LANG": "C.UTF-8",
           "PYTHONDONTWRITEBYTECODE": "1", "AWS_EC2_METADATA_DISABLED": "true", **builder_environment()}
    try:
        return run_as_nobody(["python3", "-B", *command], cwd=work, env=env, timeout=timeout)
    finally:
        if tree is None:
            shutil.rmtree(work.parent, ignore_errors=True)
