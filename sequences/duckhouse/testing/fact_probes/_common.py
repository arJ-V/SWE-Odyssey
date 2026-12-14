"""Shared helpers of the duckhouse fact probes (docs/design/duckhouse/SEQUENCE.md, "Platform facts"
and "The vendors' files").

Three kinds of probe, run by run_all.sh in the sequence's own images:

- DuckDB and dbt facts (P1-P13, P16, P17, P19, P20, P24, P25) run in the main image with no network
  (`docker run --network none`), as root, with the agent's toolchain (/opt/dh-venv: duckdb 1.5.5,
  dbt-core 1.11.17, dbt-duckdb 1.11.1); P16 also runs with the graders' toolchain.
- Data facts (D1-D21) read the generated drops and close (/srv/drops, /srv/finance-close) in the
  platform-data image, with the graders' toolchain.
- Budget facts (B1, B2) build the base repository and time it (B1 in the main image, B2 is measured by
  the base probe's grading helpers).

Each probe prints what it observed and exits 0 when the fact holds, 1 when it does not.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import textwrap
from pathlib import Path


class Checks:
    """Collects observations; exit status 0 when every check held."""

    def __init__(self, fact: str) -> None:
        self.fact, self.failed = fact, 0

    def check(self, ok: bool, what: str) -> bool:
        print(f"  {'ok  ' if ok else 'FAIL'} {what}", flush=True)
        self.failed += 0 if ok else 1
        return bool(ok)

    def note(self, what: str) -> None:
        print(f"  note {what}", flush=True)

    def done(self) -> None:
        print(f"{self.fact}: {'holds' if not self.failed else f'DOES NOT HOLD ({self.failed} check(s) failed)'}",
              flush=True)
        sys.exit(1 if self.failed else 0)


def duck():
    import duckdb
    return duckdb.connect()


def one(con, sql: str, *params):
    row = con.execute(sql, list(params)).fetchone()
    return row[0] if row and len(row) == 1 else row


PROFILE = """\
probe:
  target: dev
  outputs:
    dev:
      type: duckdb
      path: "{path}"
      threads: 4
      settings:
        TimeZone: UTC
"""


class DbtProject:
    """A throwaway dbt project in a temporary directory, run with this interpreter's dbt."""

    def __init__(self, files: dict[str, str], vars_: str = "") -> None:
        self.dir = Path(tempfile.mkdtemp(prefix="dhprobe-"))
        self.warehouse = self.dir / "probe.duckdb"
        base = {
            "dbt_project.yml": "name: probe\nversion: \"1.0\"\nconfig-version: 2\nprofile: probe\n"
                               "model-paths: [\"models\"]\nmacro-paths: [\"macros\"]\ntest-paths: [\"tests\"]\n"
                               + vars_ + "\n",
            "profiles.yml": PROFILE.format(path=self.warehouse),
        }
        for rel, text in {**base, **files}.items():
            path = self.dir / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text if rel == "dbt_project.yml" else textwrap.dedent(text))

    def write(self, rel: str, text: str) -> None:
        path = self.dir / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(textwrap.dedent(text))

    def dbt(self, *args: str, env: dict | None = None) -> subprocess.CompletedProcess:
        environment = {**os.environ, "DBT_SEND_ANONYMOUS_USAGE_STATS": "false", **(env or {})}
        return subprocess.run([sys.executable, "-m", "dbt.cli.main", *args, "--project-dir", str(self.dir),
                               "--profiles-dir", str(self.dir)], cwd=self.dir, env=environment,
                              capture_output=True, text=True, timeout=600)

    def query(self, sql: str):
        import duckdb
        con = duckdb.connect(str(self.warehouse), read_only=True)
        try:
            return con.execute(sql).fetchall()
        finally:
            con.close()

    def cleanup(self) -> None:
        shutil.rmtree(self.dir, ignore_errors=True)


def tail(done: subprocess.CompletedProcess, n: int = 1500) -> str:
    return (done.stdout + done.stderr)[-n:]


# --- data facts (D*): the generated drops and close, in the platform-data image ---------------------

DROPS_ROOT = os.environ.get("DH_DROPS_ROOT", "/srv/drops")
CLOSE_ROOT = os.environ.get("DH_CLOSE_ROOT", "/srv/finance-close")


def drops():
    """An in-memory DuckDB over the drops, UTC session, with views of every feed as text."""
    import duckdb
    con = duckdb.connect()
    con.execute("set TimeZone = 'UTC'")
    tb = f"{DROPS_ROOT}/tallybird"
    for feed in ("customers", "subscription_events", "invoices", "invoice_lines", "credit_notes"):
        con.execute(f"create view tb_{feed} as select * from read_csv('{tb}/{feed}/*/*.csv', all_varchar=true, "
                    f"hive_partitioning=true, filename=true, union_by_name=true)")
    con.execute(f"create view rb as select json, dt, filename from read_ndjson_objects("
                f"'{DROPS_ROOT}/rookbook/accounts/*/*.jsonl', hive_partitioning=true, filename=true)")
    con.execute(f"create view sk as select * from read_parquet('{DROPS_ROOT}/siskin/events/*/*.parquet', "
                f"hive_partitioning=true, filename=true)")
    con.execute(f"create view sk_dir as select * from read_csv('{DROPS_ROOT}/siskin/org_directory/*/*.csv', "
                f"all_varchar=true, hive_partitioning=true, filename=true)")
    for feed in ("tickets", "ticket_events"):
        con.execute(f"create view pl_{feed} as select * from read_csv('{DROPS_ROOT}/plover/{feed}/*/*.csv', "
                    f"all_varchar=true, hive_partitioning=true, filename=true)")
    return con


SEED_MANIFEST = Path(__file__).resolve().parent / "seed_manifest.json"


def drops_digest(root: str | Path) -> str:
    """The generator's digest of a drop tree (seedgen/generate.py, drops_digest)."""
    import hashlib
    root, digest = Path(root), hashlib.sha256()
    for path in sorted(p for p in root.rglob("*") if p.is_file()):
        digest.update(path.relative_to(root).as_posix().encode() + b"\0")
        digest.update(hashlib.sha256(path.read_bytes()).hexdigest().encode() + b"\n")
    return digest.hexdigest()


def manifest() -> dict:
    """The generator's manifest: the graders' checked-in copy (seed_manifest.json beside this file; never
    in an image, regenerated by regen_manifest.sh), checked to describe exactly the drops under test."""
    import json
    m = json.loads(SEED_MANIFEST.read_text())
    seen = drops_digest(DROPS_ROOT)
    if m.get("drops_digest") != seen:
        raise SystemExit(f"{SEED_MANIFEST.name} does not describe {DROPS_ROOT} (digest {seen}, manifest "
                         f"{m.get('drops_digest')}): run regen_manifest.sh")
    return m


DUBLIN = "timezone('UTC', timezone('Europe/Dublin', strptime({}, '%Y-%m-%d %H:%M:%S')))"
CHICAGO = "timezone('UTC', timezone('America/Chicago', strptime({}, '%Y-%m-%d %H:%M:%S')))"
