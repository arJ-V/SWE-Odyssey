"""Infrastructure for the production generator: the postmaster, SQL, and the base release's cdcctl.

Nothing here reads a clock: every timestamp written is explicit (PROBES-P change 1).
"""
import datetime as dt
import os
import subprocess
import time

import duckdb
import psycopg

PGDATA = "/tmp/pgdata"
OUT = "/out"
BASE_REPO = "/opt/base-repo"
CDCCTL = "/opt/base-cdcctl"
UTC = dt.timezone.utc
WAREHOUSE = f"{OUT}/warehouse.duckdb"
DR_WAREHOUSE = "/tmp/dr/warehouse.duckdb"
TABLES = ["invoices", "invoice_lines", "payments", "refunds", "support_tickets", "contracts", "contract_events",
          "addresses", "price_lists", "products"]
T0 = time.monotonic()


def log(msg):
    print(f"[gen {time.monotonic() - T0:7.1f}s] {msg}", flush=True)


def duck(fn):
    con = duckdb.connect(WAREHOUSE)
    try:
        return fn(con)
    finally:
        con.close()

MASK_KEYS = {
    "CDC_MASK_KEY_V1": "fernbrook-warehouse-mask-v1-2f8c61d04e",
    "CDC_MASK_KEY_V2": "fernbrook-warehouse-mask-v2-9a37e5b2c1",
}


def sh(*cmd, user=None, check=True, env=None, capture=False):
    full = (["gosu", user] if user else []) + list(cmd)
    return subprocess.run(full, check=check, env=env, text=True,
                          stdout=subprocess.PIPE if capture else None)


def iso(t: dt.datetime) -> str:
    return t.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


class Postgres:
    """The production cluster during generation: trust on loopback, then production's pg_hba."""

    def __init__(self, data=PGDATA, port=5432):
        self.data, self.port = data, port

    def initdb(self):
        os.makedirs(self.data, exist_ok=True)
        sh("chown", "postgres", self.data)
        sh("initdb", "-D", self.data, "--locale=C", "--encoding=UTF8", "--wal-segsize=1", "-U", "postgres",
           user="postgres", capture=True)
        with open(os.path.join(self.data, "postgresql.conf"), "a") as f:
            f.write("\n".join([
                "listen_addresses = '*'", "wal_level = logical", "max_replication_slots = 16",
                "max_wal_senders = 16", "fsync = off", "full_page_writes = off", "autovacuum = off",
                "max_wal_size = 256MB", "log_min_messages = warning",
                "shared_buffers = 256MB", "",
            ]))
        self.hba(generation=True)

    def hba(self, generation: bool):
        lines = ["local all postgres trust"]
        if generation:
            lines += ["host replication all 127.0.0.1/32 trust", "host all all 127.0.0.1/32 trust"]
        else:
            lines += ["local all all scram-sha-256",
                      "host replication cdc_builder samenet scram-sha-256",
                      "host all all samenet scram-sha-256"]
        with open(os.path.join(self.data, "pg_hba.conf"), "w") as f:
            f.write("\n".join(lines) + "\n")

    def start(self, listen="127.0.0.1"):
        sh("pg_ctl", "-D", self.data, "-o", f"-c listen_addresses='{listen}' -c port={self.port}", "-w", "-l",
           f"/tmp/pg-{self.port}.log", "start", user="postgres", capture=True)

    def stop(self):
        sh("pg_ctl", "-D", self.data, "-m", "fast", "-w", "stop", user="postgres", capture=True)

    def psql_file(self, path, db="postgres"):
        sh("psql", "-X", "-q", "-v", "ON_ERROR_STOP=1", "-U", "postgres", "-p", str(self.port), "-d", db, "-f", path,
           user="postgres", capture=True)

    def connect(self, db="shop", user="postgres"):
        return psycopg.connect(host="127.0.0.1", port=self.port, user=user, dbname=db, autocommit=True)


class Driver:
    """The base release's cdcctl, in one JVM (GenDriver.java), against one slot and warehouse."""

    def __init__(self, name, slot, warehouse):
        self.name = name
        env = dict(os.environ)
        env.update(MASK_KEYS)
        env.update(PGHOST="127.0.0.1", PGPORT="5432", PGDATABASE="shop", PGUSER="cdc_builder", PGPASSWORD="unused",
                   CDC_SLOT=slot, CDC_WAREHOUSE=warehouse, CDC_LOG_LEVEL="WARN",
                   JAVA_HOME="/opt/java/openjdk", CDC_GATE_JAR="/nonexistent")
        self.env = env
        self.proc = subprocess.Popen(
            ["/opt/java/openjdk/bin/java", "-Xmx1g", "-XX:+UseSerialGC", "-cp", f"/gen/driver:{CDCCTL}/lib/*", "GenDriver"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, env=env, cwd=BASE_REPO)
        self.seconds = 0.0

    def run(self, when, *args, ok=True):
        t0 = time.monotonic()
        line = (f"@{iso(when)}\t" if when else "") + "\t".join(["--root", BASE_REPO, *args])
        self.proc.stdin.write(line + "\n")
        self.proc.stdin.flush()
        out = []
        while True:
            got = self.proc.stdout.readline()
            if not got:
                raise RuntimeError(f"{self.name} driver died; last output:\n" + "".join(out[-30:]))
            if got.startswith("__RC__ "):
                rc = int(got.split()[1])
                break
            out.append(got)
        self.seconds += time.monotonic() - t0
        text = "".join(out)
        if ok and rc != 0:
            raise RuntimeError(f"{self.name}: cdcctl {' '.join(args)} exited {rc}:\n{text[-3000:]}")
        return rc, text

    def child(self, when, *args, extra_env=None):
        """One cdcctl process of its own (the drill: a fault point kills it)."""
        env = dict(self.env)
        env["CDC_NOW"] = iso(when)
        env.update(extra_env or {})
        return subprocess.run([f"{CDCCTL}/bin/cdcctl", "--root", BASE_REPO, *args], env=env, cwd=BASE_REPO,
                              text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)

    def close(self):
        self.proc.stdin.close()
        self.proc.wait(timeout=60)


def drained(conn, slot):
    """After a sync: nothing the publication carries is left in the slot (determinism guard)."""
    n = conn.execute("SELECT count(*) FROM pg_logical_slot_peek_binary_changes(%s, NULL, NULL, 'proto_version', '1', "
                     "'publication_names', 'cdc_main')", (slot,)).fetchone()[0]
    if n:
        raise SystemExit(f"sync-once left {n} message(s) in {slot}: the generator's history would not be reproducible")
