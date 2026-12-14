"""PC-01 (probe): the design's clean-start assertion (SEQUENCE.md 2.3) after grade-reset, read as
the verifier from the catalog only: exactly production's slots at the positions recorded in
platform.production_meta, no shop_rh_* database, and the backlog digest as at generation."""

import os
import subprocess
from pathlib import Path


def identity(who: str) -> dict:
    path = Path(os.environ["ATLAS_IDENTITIES"]) / who / "credentials.env"
    return dict(line.split("=", 1) for line in path.read_text().splitlines() if "=" in line)


def sql(q: str, db: str = "shop") -> str:
    env = {"PATH": "/usr/bin:/bin", **identity("verifier"), "PGDATABASE": db}
    done = subprocess.run(["psql", "-X", "-At", "-F", " ", "-c", q], capture_output=True, text=True, env=env, timeout=60)
    assert done.returncode == 0, done.stderr
    return done.stdout.strip()


def test_reference_line():
    assert "probe reference" in (Path(os.environ["ATLAS_REPO"]) / "README.md").read_text()


def test_clean_start():
    slots = sql("SELECT slot_name, confirmed_flush_lsn, restart_lsn, catalog_xmin FROM pg_replication_slots "
                "WHERE slot_name !~ '^fb_' ORDER BY 1")
    assert [line.split()[0] for line in slots.splitlines()] == ["cdcbridge_dr", "cdcbridge_main", "ledger_audit"], slots
    assert sql("SELECT count(*) FROM pg_database WHERE datname LIKE 'shop_rh_%'") == "0"
    recorded = sql("SELECT slot_name, confirmed_flush_lsn, restart_lsn, catalog_xmin FROM platform.production_meta "
                   "WHERE slot_name !~ '^fb_' ORDER BY 1", db="postgres")
    assert slots == recorded, (slots, recorded)
    ident = sql("SELECT system_identifier FROM pg_control_system()", db="postgres")
    assert sql("SELECT DISTINCT system_identifier FROM platform.production_meta", db="postgres") == ident
    print("slots at grading:", slots)
