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
    ag.repo_copy()                           # a private, world-readable copy of the grading tree to mutate
    ag.changed_since_start(["bin", "gate"])  # files under these paths that differ from the start tree
    ag.package_service(ag.repo(), "services/poster", shared=("common",))   # support.package_service
    ag.function_code_matches("ll-poster", zip_bytes)             # deployed CodeSha256 == the package
    ag.api_url("LedgerAPI", "prod", "/captures")                 # the stage URL of a REST API, by name
"""

from __future__ import annotations

import base64
import hashlib
import io
import os
import shutil
import subprocess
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


def repo_copy(source: Path | None = None) -> Path:
    """A private copy of the grading tree (or `source`) that `nobody` can read; the caller may edit it."""
    target = Path(tempfile.mkdtemp(prefix="atlas-copy-", dir="/tmp")) / "repo"
    shutil.copytree(source or repo(), target, symlinks=True,
                    ignore=shutil.ignore_patterns(".git", "__pycache__", "*.pyc"))
    for path in [target.parent, target, *target.rglob("*")]:
        path.chmod(0o755 if path.is_dir() or os.access(path, os.X_OK) else 0o644)
    return target


def run_tool(tool: str, *args: str, tree: Path | None = None, timeout: float = 120) -> tuple[int, str]:
    """Run the repository's command-line tool (`bin/<tool> <args>`) and return (exit code, output).

    The agent's code never runs in the grader's process or with its keys: it runs in a subprocess
    as the unprivileged user `nobody`, on a private copy of the grading tree (or on `tree`, a copy
    from repo_copy() that the caller has edited), with a minimal environment and no AWS credentials.
    """
    work = tree or repo_copy()
    env = {"PATH": "/opt/venv/bin:/usr/local/bin:/usr/bin:/bin", "HOME": "/tmp", "LANG": "C.UTF-8",
           "PYTHONDONTWRITEBYTECODE": "1", "AWS_EC2_METADATA_DISABLED": "true"}
    command = ["python3", "-B", f"bin/{tool}", *args]
    if os.geteuid() == 0 and shutil.which("setpriv"):
        command = ["setpriv", "--reuid=nobody", "--regid=nogroup", "--clear-groups", *command]
    try:
        done = subprocess.run(command, cwd=work, env=env, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        return 124, f"timed out after {timeout:.0f}s\n{exc.stdout or ''}{exc.stderr or ''}"
    return done.returncode, done.stdout + done.stderr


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
    full = ["python3", "-B", *command]
    if os.geteuid() == 0 and shutil.which("setpriv"):
        full = ["setpriv", "--reuid=nobody", "--regid=nogroup", "--clear-groups", *full]
    try:
        done = subprocess.run(full, cwd=work, env=env, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        return 124, f"timed out after {timeout:.0f}s\n{exc.stdout or ''}{exc.stderr or ''}"
    finally:
        if tree is None:
            shutil.rmtree(work.parent, ignore_errors=True)
    return done.returncode, done.stdout + done.stderr
