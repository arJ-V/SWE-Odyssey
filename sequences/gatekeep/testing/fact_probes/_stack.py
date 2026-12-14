"""Shared by the platform- and data-fact probes added in BUILD phase 1 (P1, P3-P6, D1, D2, D4,
D6, D8, B9): the sequence's own images, run directly with Docker on a Linux host.

    image()               the agent image (GK_IMAGE, default gk-env-agent: `docker build --target
                          agent -t gk-env-agent sequences/gatekeep/environment`)
    pfacts(bin)           build ./pfacts offline in that image against its vendored set and run one
                          binary, no network; returns (exit code, output)
    Stack()               a context manager: Postgres 17.12 (the environment's digest and initdb)
                          and the agent image on a private network, the builder's password a random
                          value set at start and kept in memory only; .main(cmd) runs a shell command
                          in main as root (the agent), .deploy() runs `bin/gatectl deploy --all`,
                          .up() starts the gateway and the dev upstreams, .http(...) calls them
                          from inside main. Everything is removed on exit.
"""
from __future__ import annotations

import json
import os
import secrets
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ENV = HERE.parent.parent / "environment"
PG_IMAGE = "postgres:17.12-alpine@sha256:f9cf3e1f0066f0eb0c48707d864f0ac5941e9ff454a072077d97a4d278d07d73"


def image() -> str:
    return os.environ.get("GK_IMAGE", "gk-env-agent")


def sh(*args: str, check: bool = True, input: str | None = None) -> subprocess.CompletedProcess:
    done = subprocess.run(list(args), capture_output=True, text=True, input=input)
    if check and done.returncode != 0:
        raise SystemExit(f"{' '.join(args[:4])}...: {(done.stdout + done.stderr).strip()[-1500:]}")
    return done


def pfacts(binary: str) -> tuple[int, str]:
    script = ("cp -r /probe /tmp/p && cd /tmp/p && CARGO_TARGET_DIR=/tmp/p/target cargo build -q --offline --locked "
              f"--bin {binary} 2>&1 && /tmp/p/target/x86_64-unknown-linux-musl/debug/{binary}")
    done = sh("docker", "run", "--rm", "--network", "none", "--cpus", "4", "-v", f"{HERE / 'pfacts'}:/probe:ro",
              "--label", "gk-fact-probe=1", image(), "sh", "-c", script, check=False)
    return done.returncode, done.stdout + done.stderr


def report(fact: str, holds: bool, output: str) -> None:
    if output.strip():
        print(output.rstrip())
    print(f"{fact}: {'HOLDS' if holds else 'DOES NOT HOLD'}")
    sys.exit(0 if holds else 1)


class Stack:
    def __enter__(self) -> "Stack":
        self.tag = "gkfp-" + secrets.token_hex(4)
        self.password = secrets.token_hex(16)
        sh("docker", "network", "create", "--internal", self.tag)
        sh("docker", "run", "-d", "--name", f"{self.tag}-db", "--network", self.tag, "--network-alias", "db",
           "--tmpfs", "/var/lib/postgresql/data:mode=0700", "-e", "POSTGRES_DB=gatekeep", "-e", "POSTGRES_PASSWORD=initdb-only",
           "-v", f"{ENV / 'platform/initdb'}:/docker-entrypoint-initdb.d:ro", "--label", "gk-fact-probe=1", PG_IMAGE)
        sh("docker", "run", "-d", "--name", f"{self.tag}-main", "--network", self.tag, "--cpus", "4", "--memory", "6g",
           "-e", "PGHOST=db", "-e", "PGPORT=5432", "-e", "PGDATABASE=gatekeep", "-e", "PGUSER=builder",
           "-e", "PGSSLMODE=disable", "-e", f"PGPASSWORD={self.password}", "-e", "GK_CLOCK=manual",
           "-e", "GK_CLOCK_START=2026-03-02T09:00:00Z", "--label", "gk-fact-probe=1", image(), "sleep", "infinity")
        deadline = time.monotonic() + 90
        while sh("docker", "exec", f"{self.tag}-db", "pg_isready", "-h", "127.0.0.1", "-U", "postgres", "-d", "gatekeep", check=False).returncode:
            if time.monotonic() > deadline:
                raise SystemExit("postgres did not start")
            time.sleep(0.5)
        time.sleep(1)
        self.superuser(f"ALTER ROLE builder WITH LOGIN PASSWORD '{self.password}'")
        return self

    def __exit__(self, *exc) -> None:
        sh("docker", "rm", "-f", f"{self.tag}-main", f"{self.tag}-db", check=False)
        sh("docker", "network", "rm", self.tag, check=False)

    def superuser(self, sql: str) -> str:
        return sh("docker", "exec", f"{self.tag}-db", "psql", "-X", "-q", "-At", "-v", "ON_ERROR_STOP=1",
                  "-U", "postgres", "-d", "gatekeep", "-c", sql).stdout

    def main(self, command: str, check: bool = True) -> subprocess.CompletedProcess:
        return sh("docker", "exec", "-w", "/app", f"{self.tag}-main", "sh", "-c", command, check=check)

    def python(self, script: str, check: bool = True) -> subprocess.CompletedProcess:
        return sh("docker", "exec", "-i", "-w", "/app", f"{self.tag}-main", "/opt/atlas-grader/bin/python", "-I", "-",
                  check=check, input=script)

    def deploy(self) -> str:
        return self.main("bin/gatectl deploy --all").stdout

    def up(self) -> None:
        self.main("bin/gatectl up")

    def token(self, tenant: str, scopes: str = "plan") -> str:
        return self.main(f"bin/gatectl token mint --tenant {tenant} --scopes {scopes}").stdout.strip()

    def http(self, method: str, target: str, headers: dict | None = None, port: int = 8080) -> tuple[int, dict, str]:
        """A request from inside main, the target sent byte for byte."""
        script = f"""
import http.client, json
c = http.client.HTTPConnection('127.0.0.1', {port}, timeout=30)
c.putrequest({method!r}, {target!r}, skip_accept_encoding=True)
for k, v in {json.dumps(headers or {})}.items():
    c.putheader(k, v)
c.endheaders()
r = c.getresponse()
print(json.dumps([r.status, dict(r.getheaders()), r.read().decode(errors='replace')]))
"""
        status, hdrs, body = json.loads(self.python(script).stdout)
        return status, hdrs, body

    def admin(self, method: str, target: str) -> dict:
        token = self.main("cat .gatekeep/admin-token").stdout.strip()
        status, _, body = self.http(method, target, {"X-GK-Admin-Token": token}, port=9901)
        return json.loads(body) if status == 200 else {"status": status, "body": body}

    def upstream_log(self) -> list[dict]:
        text = self.main("cat .gatekeep/upstream-requests.jsonl", check=False).stdout
        return [json.loads(line) for line in text.splitlines() if line.strip()]
