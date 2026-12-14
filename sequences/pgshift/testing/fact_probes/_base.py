"""Helpers of the probes that need the base repository (run_base.sh): they run in the sequence's own
`main` container of a devstack (scripts/atlas/devstack.py) whose /app is the base, deployed by the
platform's setup (`state PSP-1`), as root with the builder identity of main's environment (PGHOST,
PGUSER, PGPASSFILE=/shared/agent/pgpass) and the grader venv's psycopg."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import time
import urllib.error
import urllib.request

import psycopg
import yaml

APP = "/app"
HOSTS = {"db": ("db", 5432), "replica": ("replica", 5432), "session": ("pgbouncer", 6432), "tx": ("pgbouncer", 6432)}


def connect(target: str = "db", autocommit: bool = True, **kw) -> psycopg.Connection:
    host, port = HOSTS[target]
    dbname = "crateline_tx" if target == "tx" else "crateline"
    kw.setdefault("prepare_threshold", None if target in ("session", "tx") else 5)
    return psycopg.connect(host=host, port=port, dbname=dbname, connect_timeout=10, autocommit=autocommit, **kw)


def one(conn, sql, params=None):
    row = conn.execute(sql, params).fetchone()
    return None if row is None else (row[0] if len(row) == 1 else row)


def app_env(process: str, root: str = APP, **extra) -> dict:
    spec = yaml.safe_load(open(f"{root}/config/processes.yml"))[process]
    env = dict(os.environ)
    env.update({k: str(v) for k, v in spec.get("env", {}).items()})
    env.update({k: str(v) for k, v in extra.items()})
    return env


def sh(cmd, env=None, cwd: str = APP, timeout: float = 600) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, shell=isinstance(cmd, str), env=env, cwd=cwd, capture_output=True, text=True, timeout=timeout)


def tree_copy() -> str:
    """A scratch copy of the base repository (tmp/ and log/ left out)."""
    d = tempfile.mkdtemp(prefix="base_", dir="/tmp")
    shutil.copytree(APP, d, dirs_exist_ok=True, ignore=shutil.ignore_patterns("tmp", "log", ".git"))
    return d


def http(method: str, port: int, path: str, token: str | None = None, body=None, timeout: float = 30):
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


def up() -> None:
    r = sh("bin/shiftctl up", timeout=180)
    assert r.returncode == 0, r.stdout + r.stderr


def down() -> None:
    sh("bin/shiftctl down", timeout=120)
