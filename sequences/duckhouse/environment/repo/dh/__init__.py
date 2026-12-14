"""The warehouse's tool: where things are, and how dbt is run.

Environment (all optional):
  DH_WAREHOUSE       the DuckDB file (default warehouse/duckhouse.duckdb)
  DH_PROD_WAREHOUSE  production's warehouse, read-only (default /srv/warehouse-prod/duckhouse.duckdb);
                     `dh deploy --all` starts from a copy of it when DH_WAREHOUSE does not exist
  DH_WORK            dbt's target and logs (default .dh/)
  DH_DROPS_ROOT      the vendors' drops, the landing (default /srv/drops)
  DH_CLOSE_ROOT      finance's close (default /srv/finance-close)
  DH_LAKE_ROOT       where exports go (default .lake/)
  DH_PROJECT         the dbt project (default: the repository this package is in)
  DH_PROFILES_DIR    where profiles.yml is (default: the project)
  DH_RUN_TIME        the time recorded for runs and releases in the ledger (default: now, UTC)
"""

from __future__ import annotations

import datetime as dt
import os
import subprocess
import sys
from pathlib import Path

REPO = Path(os.environ["DH_PROJECT"]).resolve() if os.environ.get("DH_PROJECT") else Path(__file__).resolve().parent.parent
# dbt's own entry point (what the `dbt` command runs), with this interpreter.
DBT_MAIN = "import sys; from dbt.cli.main import cli; sys.exit(cli())"


def _path(var: str, default: str) -> Path:
    value = Path(os.environ.get(var) or default)
    return value if value.is_absolute() else REPO / value


def warehouse() -> Path:
    return _path("DH_WAREHOUSE", "warehouse/duckhouse.duckdb")


def prod_warehouse() -> Path:
    return _path("DH_PROD_WAREHOUSE", "/srv/warehouse-prod/duckhouse.duckdb")


def work() -> Path:
    return _path("DH_WORK", ".dh")


def drops_root() -> Path:
    return _path("DH_DROPS_ROOT", "/srv/drops")


def close_root() -> Path:
    return _path("DH_CLOSE_ROOT", "/srv/finance-close")


def lake_root() -> Path:
    return _path("DH_LAKE_ROOT", ".lake")


def profiles_dir() -> Path:
    return _path("DH_PROFILES_DIR", str(REPO))


def releases_dir() -> Path:
    return REPO / "releases"


def run_time() -> dt.datetime:
    """When this run happened, for the ledger: DH_RUN_TIME (ISO 8601) if set, else now (UTC, naive)."""
    text = os.environ.get("DH_RUN_TIME")
    if text:
        value = dt.datetime.fromisoformat(text.replace("Z", "+00:00"))
        return value.astimezone(dt.timezone.utc).replace(tzinfo=None) if value.tzinfo else value
    return dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)


def env() -> dict:
    out = dict(os.environ)
    out.update(DH_WAREHOUSE=str(warehouse()), DH_DROPS_ROOT=str(drops_root()), DH_CLOSE_ROOT=str(close_root()),
               DBT_SEND_ANONYMOUS_USAGE_STATS="false", DO_NOT_TRACK="1")
    return out


def dbt(*args: str, quiet: bool = False) -> int:
    """Run dbt with this interpreter, on this repository, writing under DH_WORK."""
    warehouse().parent.mkdir(parents=True, exist_ok=True)
    command = [sys.executable, "-B", "-c", DBT_MAIN, *args, "--project-dir", str(REPO), "--profiles-dir",
               str(profiles_dir()), "--target-path", str(work() / "target"), "--log-path", str(work() / "logs")]
    if quiet:
        done = subprocess.run(command, cwd=REPO, env=env(), capture_output=True, text=True)
        if done.returncode != 0:
            sys.stdout.write("\n".join((done.stdout + done.stderr).splitlines()[-40:]) + "\n")
        return done.returncode
    return subprocess.run(command, cwd=REPO, env=env()).returncode
