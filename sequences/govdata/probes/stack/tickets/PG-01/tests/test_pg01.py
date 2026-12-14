"""PG-01 (probe): govdata's clean-start assertion (SEQUENCE.md 2.3.1) after grade-reset, as the
verifier from the catalog: role digest (attributes, memberships with options and grantor, role
settings), database list, ACLs, policies, default privileges and a data digest equal the truth the
production stage recorded; nothing in the rehearsal namespace."""

import os
import subprocess
import time
from pathlib import Path

HERE = Path(__file__).parent


def identity(who: str) -> dict:
    path = Path(os.environ["ATLAS_IDENTITIES"]) / who / "credentials.env"
    return dict(line.split("=", 1) for line in path.read_text().splitlines() if "=" in line)


def psql(args: list, db: str = "wh") -> str:
    env = {"PATH": "/usr/bin:/bin", **identity("verifier"), "PGDATABASE": db}
    done = subprocess.run(["psql", "-X", "-At", *args], capture_output=True, text=True, env=env, timeout=120)
    assert done.returncode == 0, done.stderr
    return done.stdout.strip()


def test_reference_line():
    assert "probe reference" in (Path(os.environ["ATLAS_REPO"]) / "README.md").read_text()


def test_clean_start():
    t0 = time.monotonic()
    got = psql(["-f", str(HERE / "digest.sql")])
    assert got == (HERE / "catalog.truth").read_text().strip(), got
    print(f"clean-start digest in {time.monotonic() - t0:.1f}s")


def test_no_rehearsal_objects():
    roles = psql(["-c", r"SELECT string_agg(rolname, ',') FROM pg_roles WHERE rolname ~ '^rh[0-9]_' OR rolname ~ '^rh_try_'"])
    dbs = psql(["-c", "SELECT string_agg(datname, ',') FROM pg_database WHERE datname LIKE 'wh_rh_%'"])
    assert roles == "" and dbs == "", (roles, dbs)
