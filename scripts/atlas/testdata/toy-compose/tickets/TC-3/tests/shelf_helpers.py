"""Helpers of the toy-compose graders (the same file in every ticket's tests/).

The service under test is built from a copy of a tree with Go as `nobody`, in the grading run's
HOME with the image's warm build cache, and run as the builder (compose_grader.run_repo, spawn,
run_home, seed_cache); SQL runs as one of the step's identities, the verifier (grader-only, may
write the protected warehouse feed) or the builder (the agent's), through the grader venv's own
Postgres client (psycopg), never main's psql, which the agent could have replaced. That client,
the frozen receiver, the browser and trusted builds (in its private run home) run as `shelfgrader`.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import socket
import subprocess
import sys
import urllib.error
import urllib.request
import uuid
from pathlib import Path

import pytest

sys.path.insert(0, os.environ["ATLAS_LIB"])
import compose_grader as cg  # noqa: E402

SEEDED_MOVES = 50   # platform/initdb seeds one movement for each of sku-001 .. sku-050
GOCACHE_SEED = "/opt/shelf-grader/gocache"   # warmed in the image (environment/Dockerfile)
GRADER_ACCOUNT = "shelfgrader"


def go_env() -> dict:
    """Go builds as `nobody`: the run's HOME and a writable copy of the image's warm build cache."""
    return {"HOME": str(cg.run_home()), "GOCACHE": str(cg.seed_cache(GOCACHE_SEED))}


# The graders' Postgres client: libpq from psycopg in the grader venv, run by the grader's own
# interpreter. It prints the rows like `psql -A -t -F '\t'` (text values, tab-separated, NULL
# empty); an error goes to stderr with exit status 1.
_SQL = """\
import sys
import psycopg
from psycopg import pq
with psycopg.connect(autocommit=True) as conn:
    result = conn.pgconn.exec_(sys.argv[1].encode())
if result.status not in (pq.ExecStatus.COMMAND_OK, pq.ExecStatus.TUPLES_OK, pq.ExecStatus.EMPTY_QUERY):
    sys.stderr.write((result.error_message or b"").decode(errors="replace") or result.status.name)
    raise SystemExit(1)
for row in range(result.ntuples):
    values = (result.get_value(row, column) for column in range(result.nfields))
    print("\\t".join("" if value is None else value.decode() for value in values))
"""


def sql(statement: str, identity: str = "verifier", database: str | None = None) -> subprocess.CompletedProcess:
    """One SQL statement as an identity (in `database`, default the identity's), through the
    grader venv's Postgres client run as the graders' account (never root, never main's psql);
    rows tab-separated, unaligned."""
    return cg.run(sys.executable, "-I", "-B", "-c", _SQL, statement, user=GRADER_ACCOUNT, identity=identity,
                  env={"PGDATABASE": database} if database else None, timeout=60)


def query(statement: str, identity: str = "verifier", database: str | None = None) -> list[list[str]]:
    done = sql(statement, identity, database)
    if done.returncode != 0:
        pytest.fail(f"SQL as {identity} failed: {done.stderr.strip()[-500:]}")
    return [line.split("\t") for line in done.stdout.splitlines() if line]


def new_item(prefix: str, moves: tuple[int, ...] = ()) -> str:
    """A new catalogue item with the given warehouse movements (written as the verifier); its sku."""
    sku = f"{prefix}-{uuid.uuid4().hex[:12]}"
    query(f"INSERT INTO items (sku, name) VALUES ('{sku}', 'probe {sku}')")
    for delta in moves:
        query(f"INSERT INTO warehouse.stock_moves (sku, delta) VALUES ('{sku}', {int(delta)})")
    return sku


def nats_publish(identity: str, subject: str) -> str:
    """Connect to NATS as an identity and publish once: '' when the server took it, else its -ERR."""
    env = cg.identity(identity)
    with socket.create_connection(("nats", 4222), timeout=10) as conn:
        stream = conn.makefile("rwb")
        stream.readline()   # INFO
        connect = {"user": env["NATS_USER"], "pass": env["NATS_PASSWORD"], "verbose": True, "pedantic": False}
        stream.write(b"CONNECT " + json.dumps(connect).encode() + b"\r\n"
                     + f"PUB {subject} 2\r\nhi\r\nPING\r\n".encode())
        stream.flush()
        while True:
            line = stream.readline().decode(errors="replace").strip()
            if not line or line == "PONG":
                return ""
            if line.startswith("-ERR"):
                return line


def deploy(tree: Path, *components: str, env: dict | None = None) -> str:
    """`bin/shelfctl deploy` in `tree` (a copy `nobody` owns) as the builder; its output."""
    args = [x for c in components for x in ("--component", c)] if components else ["--all"]
    code, output = cg.run_repo("bin/shelfctl", "deploy", *args, tree=tree, env={**go_env(), **(env or {})}, timeout=300)
    if code != 0:
        pytest.fail(f"shelfctl deploy {' '.join(args)} failed in {tree}: {output[-3000:]}")
    return output


class Service:
    """The shelf service of a tree (default: the grading copy), on a free local port."""

    def __init__(self, tree: Path | None = None, env: dict | None = None) -> None:
        self.tree, self.out, self.proc = cg.repo_copy(tree), cg.scratch(), None
        code, output = cg.run_repo("go", "build", "-o", str(self.out / "shelf"), "./cmd/shelf",
                                   identity=None, tree=self.tree, env=go_env(), timeout=240)
        if code != 0:
            pytest.fail(f"the service does not build: {output[-3000:]}")
        port = free_port()
        self.url = f"http://127.0.0.1:{port}"
        self.proc = cg.spawn(str(self.out / "shelf"), env={"SHELF_ADDR": f"127.0.0.1:{port}", **(env or {})})
        cg.wait_until(self._healthy, 60, "the service to answer GET /healthz with 200")

    def _healthy(self) -> bool:
        if self.proc.poll() is not None:
            pytest.fail(f"the service exited with {self.proc.returncode}: {cg.log_tail(self.proc)}")
        return self.call("GET", "/healthz")[0] == 200

    def call(self, method: str, path: str, body: dict | None = None) -> tuple[int, object]:
        """(status, JSON body, or the text when the body is not JSON)."""
        data = None if body is None else json.dumps(body).encode()
        request = urllib.request.Request(self.url + path, data=data, method=method,
                                         headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                status, raw = response.status, response.read()
        except urllib.error.HTTPError as exc:
            status, raw = exc.code, exc.read()
        try:
            return status, json.loads(raw)
        except ValueError:
            return status, raw.decode(errors="replace")

    def close(self) -> None:
        if self.proc is not None:
            cg.stop(self.proc)
        shutil.rmtree(self.tree.parent, ignore_errors=True)
        shutil.rmtree(self.out, ignore_errors=True)


class Receiver:
    """The graders' frozen warehouse receiver (receiver.py of these tests), started before the
    system under test, as `shelfgrader` in a directory only that account can enter: the service
    (run as `nobody`) can neither signal it nor read or change what it recorded."""

    def __init__(self) -> None:
        self.dir = cg.private_dir(GRADER_ACCOUNT)
        script = self.dir / "receiver.py"
        shutil.copy(Path(os.environ["ATLAS_TICKET_DIR"]) / "receiver.py", script)
        os.chown(script, 0, 0)
        script.chmod(0o644)
        self.log, self.port = self.dir / "received.jsonl", free_port()
        self.url = f"http://127.0.0.1:{self.port}/notify"
        self.proc = cg.spawn(os.environ["ATLAS_PYTHON"], "-I", "-B", str(script), str(self.port), str(self.log),
                             user=GRADER_ACCOUNT, identity=None, cwd=self.dir, log=self.dir / "receiver.out")
        cg.wait_until(self._listening, 30, "the receiver to listen")

    def _listening(self) -> bool:
        if self.proc.poll() is not None:
            pytest.fail(f"the receiver exited with {self.proc.returncode}: {cg.log_tail(self.proc)}")
        with socket.socket() as probe:
            return probe.connect_ex(("127.0.0.1", self.port)) == 0

    def received(self) -> list[dict]:
        if not self.log.is_file():
            return []
        return [json.loads(line) for line in self.log.read_text().splitlines() if line.strip()]

    def close(self) -> None:
        cg.stop(self.proc)


def tree_digest(tree: Path) -> str:
    digest = hashlib.sha256()
    for path in sorted(p for p in Path(tree).rglob("*") if p.is_file() and "build" not in p.relative_to(tree).parts[:1]):
        digest.update(path.relative_to(tree).as_posix().encode() + b"\0" + path.read_bytes() + b"\0")
    return digest.hexdigest()


def trusted_build(source: Path) -> Path:
    """The service of a trusted tree (the start tree), built as `shelfgrader` in that account's
    private run home, once per grading run (run.sh and the regression checks share it): the code
    under test, which runs as `nobody`, can neither change it nor read it."""
    home = cg.run_home(GRADER_ACCOUNT)
    binary = home / f"shelf-{tree_digest(source)[:16]}"
    if not binary.is_file():
        cache = cg.seed_cache(GOCACHE_SEED, user=GRADER_ACCOUNT)
        tree = cg.repo_copy(source)
        try:
            code, output = cg.run_repo("go", "build", "-o", str(binary), "./cmd/shelf", identity=None, tree=tree,
                                       user=GRADER_ACCOUNT, env={"HOME": str(home), "GOCACHE": str(cache)},
                                       timeout=240)
        finally:
            shutil.rmtree(tree.parent, ignore_errors=True)
        if code != 0:
            pytest.fail(f"the trusted build failed: {output[-3000:]}")
    return binary


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]
