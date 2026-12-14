"""Grading helpers of duckhouse (docs/design/duckhouse/SEQUENCE.md, "Grading toolkit" and "Protected
writes and forgery"). The master copy is sequences/duckhouse/testing/dh_lib.py; testing/sync_helpers.sh
copies it into every ticket's tests/ (each ticket ships its own copy).

Graders never use the agent's toolchain (/opt/dh-venv), never run bin/dh and never read the agent's
warehouse. They build their own warehouses from the grading copy with the graders' toolchain
(/opt/dh-grader, a read-only volume), as `nobody`, in an emptied environment, from scenario drops the
agent never saw, and read them with their own DuckDB as the graders' account:

- lock_down(): /tests and the ticket's directory to 0700 before any code under test runs.
- scenario(frame): a root-owned copy of the drops and the close (directories 0755, files 0644), cut to
  what had arrived by the frame's last day, under /tmp/odyssey-grade-* (the next step's setup scrubs it).
- build(roots): dbt build of a private copy of the grading tree, as `nobody`, into a fresh scratch
  directory; the warehouse then moves into a directory only the graders' account can enter. Passing an
  earlier warehouse makes a nightly run on a copy of it.
- manifest(): `dbt parse` of the grading tree (runs none of the agent's SQL or Python; fact P24).
- floor_ducklint(without=()): the graders' ducklint (the toolchain's package) with the start tree's config,
  --floor, over the grading tree.
- production(), deploy(warehouse, roots, tree), production_world(): the production protocol: a copy of
  production's warehouse, the start tree's release then the grading copy's, run by the start tree's own
  (frozen) dh as `nobody`, then nights of grader-written files.
- query(warehouse, sql), same_rows(a, b, table, columns), start_rows_kept(path).
"""

from __future__ import annotations

import csv
import datetime as dt
import json
import os
import re
import shutil
import stat
import sys
import tempfile
import time
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, os.environ["ATLAS_LIB"])
import compose_grader as cg  # noqa: E402

GRADER = "dhgrader"
NOBODY = "nobody"
PY = "/opt/dh-grader/bin/python"            # the graders' interpreter, on a read-only volume
DROPS = Path("/srv/drops")
CLOSE = Path("/srv/finance-close")
# Phase frames (SEQUENCE.md, "Nightly protocol"): every scenario is cut to a last day.
BASE_FRAME = {"last_day": "2026-10-31"}
NIGHTLY_FRAME = {"phase_a_end": "2026-10-19", "last_day": "2026-10-23"}

# Started with the graders' interpreter (-I -B): empties the environment, sets only what dbt needs and
# runs dbt's own entry point in-process. argv: <environment as JSON> <dbt arguments...>
LAUNCH = """\
import json, os, sys
env = json.loads(sys.argv[1])
os.environ.clear()
os.environ.update(env)
sys.argv = ["dbt"] + sys.argv[2:]
from dbt.cli.main import cli
sys.exit(cli())
"""
# The same, for a trusted tool's code: argv: <environment as JSON> <code> <arguments...>
RUN_CODE = """\
import json, os, sys
env = json.loads(sys.argv[1])
os.environ.clear()
os.environ.update(env)
code = sys.argv[2]
sys.argv = ["grader"] + sys.argv[3:]
exec(compile(code, "<grader>", "exec"))
"""
QUERY = """\
import datetime, decimal, json, sys
import duckdb
con = duckdb.connect()
con.execute("set TimeZone = 'UTC'")
if sys.argv[1] != ":memory:":
    # Attached under the name it was built with, so its views resolve: a graders' build is `warehouse`,
    # production (and every copy of it) `duckhouse`.
    name = "duckhouse" if sys.argv[1].endswith("/duckhouse.duckdb") else "warehouse"
    con.execute(f"attach '{sys.argv[1]}' as {name} (read_only)")
    con.execute(f"use {name}")
for spec in sys.argv[2:]:
    path, _, alias = spec.partition("=")
    con.execute(f"attach '{path}' " + (f"as {alias} " if alias else "") + "(read_only)")
cur = con.execute(sys.stdin.read())
names = [d[0] for d in cur.description]
def cell(v):
    if v is None or isinstance(v, (bool, int, str)):
        return v
    return str(v)
print(json.dumps({"columns": names, "rows": [[cell(v) for v in row] for row in cur.fetchall()]}))
"""
PROFILE = """\
{name}:
  target: grader
  outputs:
    grader:
      type: duckdb
      path: "{warehouse}"
      threads: 4
      settings:
        TimeZone: UTC
"""
TIMINGS: dict[str, float] = {}


def _timed(name: str, started: float) -> None:
    TIMINGS[name] = round(TIMINGS.get(name, 0) + time.monotonic() - started, 2)


# --- directories ------------------------------------------------------------------------------------

def lock_down() -> None:
    """Oracles and expected values out of reach of code under test: /tests (and with it the ticket's
    directory, the start tree and the regression checks) to 0700, root's."""
    ticket = Path(os.environ["ATLAS_TICKET_DIR"])
    for path in {ticket, ticket.parent}:
        if path.is_dir() and path != Path("/"):
            os.chmod(path, 0o700)


def _root_dir(prefix: str, mode: int = 0o755) -> Path:
    # Named odyssey-grade-*: the next step's setup scrubs those before the agent's turn, so no scenario
    # (with the graders' staged entities) outlives this grading run into an agent's view.
    path = Path(tempfile.mkdtemp(prefix=f"odyssey-grade-{prefix}", dir="/tmp"))
    os.chmod(path, mode)
    return path


def _readable(top: Path) -> None:
    for path in [top, *top.rglob("*")]:
        if not path.is_symlink():
            path.chmod(0o755 if path.is_dir() else 0o644)


def _drop_copy(tree: Path, copied: bool) -> None:
    """Remove a grading-tree copy this module made (cg.repo_copy(): /tmp/atlas-copy-*/repo), which the next
    step's setup would not scrub: it would show the next agent this step's tree and its warehouse."""
    if copied and tree.parent.name.startswith("atlas-copy-"):
        shutil.rmtree(tree.parent, ignore_errors=True)


def warehouses() -> Path:
    """Finished warehouses: a directory only the graders' account (and root) can enter."""
    path = cg.run_home(GRADER) / "warehouses"
    if not path.exists():
        path.mkdir(mode=0o700)
        uid = cg.accounts()[GRADER]
        os.chown(path, uid, uid)
    return path


# --- scenarios ---------------------------------------------------------------------------------------

@dataclass
class Roots:
    drops: Path
    close: Path

    def env(self) -> dict:
        return {"DH_DROPS_ROOT": str(self.drops), "DH_CLOSE_ROOT": str(self.close)}


DT = re.compile(r"dt=(\d{4}-\d{2}-\d{2})")
RESENT = re.compile(r"b-\d{4}-\d{2}-\d{2}-(\d{2})\.csv$")


def arrived_by(path: Path, last_day: dt.date) -> bool:
    """A drop has arrived by a day when its partition is no later (a re-sent batch arrives three days
    after its partition's date)."""
    match = DT.search(str(path))
    if not match:
        return True
    day = dt.date.fromisoformat(match.group(1))
    resent = RESENT.search(path.name)
    if resent and int(resent.group(1)) > 1:
        day += dt.timedelta(days=3)
    return day <= last_day


def scenario(frame: dict | None = None) -> Roots:
    """A root-owned copy of the drops and the close, cut to the frame's last day: what had arrived by
    then, and the closes made by then."""
    started = time.monotonic()
    frame = frame or BASE_FRAME
    last = dt.date.fromisoformat(frame["last_day"])
    base = _root_dir("dh-scenario-")
    roots = Roots(base / "drops", base / "finance-close")
    for path in DROPS.rglob("*"):
        if path.is_file() and not path.name.startswith("_") and arrived_by(path, last):
            out = roots.drops / path.relative_to(DROPS)
            out.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, out)
    roots.close.mkdir(parents=True)
    # Finance's reference files (its code list) are not tied to a close: always there.
    if (CLOSE / "reference").is_dir():
        shutil.copytree(CLOSE / "reference", roots.close / "reference")
    closed = []
    with (CLOSE / "calendar.csv").open() as fh:
        for row in csv.DictReader(fh):
            if dt.date.fromisoformat(row["closed_on"]) <= last:
                closed.append(row)
    with (roots.close / "calendar.csv").open("w", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=["month", "closed_on"], lineterminator="\n")
        writer.writeheader()
        writer.writerows(closed)
    for row in closed:
        tag = row["month"][:7]
        for kind in ("net_revenue", "mrr"):
            # Every signature of the month (signed.parquet, signed-<n>.parquet when finance signed it again).
            for src in sorted((CLOSE / kind / f"month={tag}").glob("signed*.parquet")):
                out = roots.close / kind / f"month={tag}" / src.name
                out.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(src, out)
    _readable(base)
    _timed("scenario_sec", started)
    return roots


# --- dbt with the graders' toolchain -----------------------------------------------------------------

def _project_name(tree: Path, key: str) -> str:
    text = (tree / "dbt_project.yml").read_text()
    match = re.search(rf"^{key}:\s*['\"]?([A-Za-z0-9_]+)", text, re.M)
    return match.group(1) if match else "duckhouse"


def _dbt_env(home: Path, roots: Roots | None) -> dict:
    env = {"PATH": "/usr/bin:/bin", "HOME": str(home), "LANG": "C.UTF-8", "DBT_SEND_ANONYMOUS_USAGE_STATS": "false",
           "DO_NOT_TRACK": "1", "DH_DROPS_ROOT": str(DROPS), "DH_CLOSE_ROOT": str(CLOSE)}
    if roots:
        env.update(roots.env())
    return env


@dataclass
class Build:
    code: int
    output: str
    warehouse: Path | None
    seconds: float


def build(roots: Roots, warehouse: Path | None = None, full_refresh: bool = False, tree: Path | None = None,
          args: tuple = ()) -> Build:
    """dbt build of a private copy of the grading tree (or `tree`) as `nobody`, with the graders' own
    profile, toolchain and an emptied environment, into a fresh scratch directory. Afterwards the
    warehouse moves into warehouses(). With `warehouse` (an earlier build's), a nightly run on a copy."""
    started = time.monotonic()
    copied, tree = tree is None, tree or cg.repo_copy()
    work = cg.scratch(NOBODY)
    config = _root_dir("dh-profile-")
    target = work / "warehouse.duckdb"
    (config / "profiles.yml").write_text(PROFILE.format(name=_project_name(tree, "profile"), warehouse=target))
    _readable(config)
    if warehouse is not None:
        shutil.copyfile(warehouse, target)
        os.chown(target, 65534, 65534)
    dbt_args = ["build", "--project-dir", str(tree), "--profiles-dir", str(config), "--target-path",
                str(work / "target"), "--log-path", str(work / "logs"), *(("--full-refresh",) if full_refresh else ()),
                *args]
    done = cg.run(PY, "-I", "-B", "-c", LAUNCH, json.dumps(_dbt_env(work, roots)), *dbt_args, user=NOBODY,
                  home=work, cwd=work, timeout=900)
    kept = None
    if target.is_file():
        kept = warehouses() / f"wh-{os.urandom(6).hex()}.duckdb"
        shutil.move(str(target), str(kept))
        os.chown(kept, *(cg.accounts()[GRADER],) * 2)
        os.chmod(kept, 0o600)
    shutil.rmtree(work, ignore_errors=True)
    shutil.rmtree(config, ignore_errors=True)
    _drop_copy(tree, copied)
    seconds = time.monotonic() - started
    _timed("build_sec", started)
    return Build(done.returncode, done.stdout + done.stderr, kept, seconds)


def manifest(tree: Path | None = None) -> dict:
    """The grading tree's manifest from `dbt parse` with the graders' toolchain, as `nobody`, into a fresh
    target directory (dbt parse renders Jinja with execute false and runs no SQL, hook or Python)."""
    started = time.monotonic()
    copied, tree = tree is None, tree or cg.repo_copy()
    work = cg.scratch(NOBODY)
    config = _root_dir("dh-profile-")
    (config / "profiles.yml").write_text(PROFILE.format(name=_project_name(tree, "profile"), warehouse=":memory:"))
    _readable(config)
    done = cg.run(PY, "-I", "-B", "-c", LAUNCH, json.dumps(_dbt_env(work, None)), "parse", "--project-dir", str(tree),
                  "--profiles-dir", str(config), "--target-path", str(work / "target"), "--log-path",
                  str(work / "logs"), "--no-partial-parse", user=NOBODY, home=work, cwd=work, timeout=600)
    path = work / "target" / "manifest.json"
    ok = done.returncode == 0 and path.is_file()
    data = json.loads(path.read_text()) if ok else None
    shutil.rmtree(work, ignore_errors=True)
    shutil.rmtree(config, ignore_errors=True)
    _drop_copy(tree, copied)
    if not ok:
        raise AssertionError(f"dbt parse of the grading tree failed:\n{(done.stdout + done.stderr)[-3000:]}")
    _timed("manifest_sec", started)
    return data


def floor_ducklint(without: tuple | list = (), tree: Path | None = None) -> tuple[int, str]:
    """The start tree's ducklint and ducklint.toml (minus the exemptions of the tickets in `without`),
    with --floor, run by the graders' toolchain as `nobody` over the grading tree."""
    started = time.monotonic()
    tool = _root_dir("dh-floor-")
    start = cg.start_repo()
    config = (start / "ducklint.toml").read_text()
    if without:
        blocks = re.split(r"(?m)^(?=\[\[exemptions\]\])", config)
        config = "".join(b for b in blocks if not (b.startswith("[[exemptions]]") and
                                                    re.search(r'^ticket\s*=\s*"([^"]+)"', b, re.M) and
                                                    re.search(r'^ticket\s*=\s*"([^"]+)"', b, re.M).group(1) in without))
    (tool / "ducklint.toml").write_text(config)
    _readable(tool)
    copied, tree = tree is None, tree or cg.repo_copy()
    home = cg.scratch(NOBODY)
    # The house linter of the graders' toolchain (/opt/dh-grader, the same package as main's /opt/dh-venv).
    runner = (f"import sys; from ducklint.cli import main; "
              f"sys.exit(main(['check', '--floor', '--project', {str(tree)!r}, '--config', {str(tool / 'ducklint.toml')!r}]))")
    done = cg.run(PY, "-I", "-B", "-c", RUN_CODE, json.dumps(_dbt_env(home, None)), runner, user=NOBODY, home=home,
                  cwd=home, timeout=600)
    shutil.rmtree(tool, ignore_errors=True)
    shutil.rmtree(home, ignore_errors=True)
    _drop_copy(tree, copied)
    _timed("floor_ducklint_sec", started)
    return done.returncode, done.stdout + done.stderr


def query(warehouse: Path, sql: str, attach: tuple = ()) -> list[dict]:
    """Rows of a read-only query on a grader's warehouse, as the graders' account with the graders' DuckDB;
    instants, dates and decimals as text."""
    started = time.monotonic()
    done = cg.run(PY, "-I", "-B", "-c", QUERY, str(warehouse), *map(str, attach), user=GRADER, input=sql, timeout=300)
    _timed("query_sec", started)
    if done.returncode != 0:
        raise AssertionError(f"query failed: {sql[:300]}\n{done.stderr[-2000:]}")
    data = json.loads(done.stdout)
    return [dict(zip(data["columns"], row)) for row in data["rows"]]


def query_files(sql: str) -> list[dict]:
    """Rows of a query over files (a scenario's drops and close, the start tree's seeds) with the graders'
    DuckDB, in memory, as the graders' account: the graders' own oracles."""
    return query(Path(":memory:"), sql)


def same_rows(wh_a: Path, wh_b: Path, table: str, columns: list[str]) -> list[dict]:
    """Rows of `table` (schema.name) on the named columns that one warehouse has more often than the
    other (multiset difference both ways); empty when they hold the same rows."""
    cols = ", ".join(columns)
    name_a, name_b = "warehouse", wh_b.stem
    sql = (f"select 'only_a' as side, * from (select {cols} from \"{name_a}\".{table} except all "
           f"select {cols} from \"{name_b}\".{table}) "
           f"union all select 'only_b' as side, * from (select {cols} from \"{name_b}\".{table} except all "
           f"select {cols} from \"{name_a}\".{table}) limit 50")
    return query(wh_a, sql, attach=(wh_b,))


def start_rows_kept(rel: str) -> list[list[str]]:
    """Rows of a start-tree seed (repository path) the grading copy no longer has."""
    def rows(path: Path) -> list[list[str]]:
        with path.open(newline="") as fh:
            return [r for r in csv.reader(fh)]
    start, now = cg.start_repo() / rel, cg.repo() / rel
    if not now.is_file():
        return rows(start)
    have = rows(now)
    return [r for r in rows(start) if r not in have]


def export_spec(name: str) -> dict:
    """The grading copy's export spec exports/<name>.yml, parsed by the graders' toolchain (YAML, safe load) as
    the graders' account; {} when there is none."""
    path = cg.repo() / "exports" / f"{name}.yml"
    if not path.is_file():
        return {}
    done = cg.run(PY, "-I", "-B", "-c", "import json, sys, yaml\nprint(json.dumps(yaml.safe_load(sys.stdin.read()) or {}, default=str))",
                  user=GRADER, input=path.read_text(), timeout=120)
    if done.returncode != 0:
        raise AssertionError(f"exports/{name}.yml does not parse: {done.stderr[-1000:]}")
    return json.loads(done.stdout)


def relation(warehouse: Path, name: str) -> str | None:
    """schema.name of a model's relation in a warehouse, or None."""
    rows = query(warehouse, f"select table_schema from information_schema.tables where table_name = '{name}' "
                            f"and table_catalog = current_database() order by 1 limit 1")
    return f"{rows[0]['table_schema']}.{name}" if rows else None


def record_timings(path: Path) -> None:
    data = json.loads(path.read_text()) if path.is_file() else {}
    data.update(TIMINGS)
    path.write_text(json.dumps(data, indent=1, sort_keys=True) + "\n")


# --- staging fresh entities into a scenario, as the vendors deliver them ------------------------------

TB_FEEDS = {
    "customers": ["customer_ref", "name", "currency", "country", "created_at"],
    "subscription_events": ["event_id", "subscription_id", "customer_ref", "event_type", "plan_code", "seats",
                            "effective_at", "recorded_at", "event_seq", "status", "_revision"],
    "invoices": ["invoice_id", "customer_ref", "currency", "status", "issued_at", "paid_at", "period_start",
                 "period_end", "amount_due_minor", "_revision"],
    "invoice_lines": ["line_id", "invoice_id", "_revision", "line_no", "kind", "plan_code", "quantity",
                      "unit_amount_minor", "amount_minor"],
    "credit_notes": ["credit_note_id", "customer_ref", "applies_to_invoice", "orig_ref", "currency", "amount_minor",
                     "reason", "issued_at", "voided_at"],
}
RB_FIELDS = ["account_id", "name", "domain", "segment", "owner_email", "country", "billing_ref", "is_test",
             "created_at", "updated_at", "merged_into", "churned_on", "_extracted_at"]
TB_SENTINEL = "1900-01-01 00:00:00"
UTC = dt.timezone.utc


def _last_sunday(year: int, month: int) -> dt.date:
    day = dt.date(year, month + 1, 1) - dt.timedelta(days=1) if month < 12 else dt.date(year, 12, 31)
    return day - dt.timedelta(days=(day.weekday() + 1) % 7)


def _nth_sunday(year: int, month: int, n: int) -> dt.date:
    first = dt.date(year, month, 1)
    return first + dt.timedelta(days=(6 - first.weekday()) % 7 + 7 * (n - 1))


def dublin_offset(utc_instant: dt.datetime) -> dt.timedelta:
    """Europe/Dublin's offset (summer time from the last Sunday of March to the last Sunday of October,
    01:00 UTC); the graders' own rule, never a zone database of main's."""
    y = utc_instant.year
    start = dt.datetime.combine(_last_sunday(y, 3), dt.time(1), UTC)
    end = dt.datetime.combine(_last_sunday(y, 10), dt.time(1), UTC)
    return dt.timedelta(hours=1) if start <= utc_instant < end else dt.timedelta(0)


def chicago_offset(utc_instant: dt.datetime) -> dt.timedelta:
    y = utc_instant.year
    start = dt.datetime.combine(_nth_sunday(y, 3, 2), dt.time(8), UTC)
    end = dt.datetime.combine(_nth_sunday(y, 11, 1), dt.time(7), UTC)
    return dt.timedelta(hours=-5) if start <= utc_instant < end else dt.timedelta(hours=-6)


def utc(text: str) -> dt.datetime:
    """'YYYY-MM-DD HH:MM[:SS]' as a UTC instant."""
    return dt.datetime.fromisoformat(text).replace(tzinfo=UTC)


def dublin_wall(instant: dt.datetime) -> str:
    return (instant + dublin_offset(instant)).strftime("%Y-%m-%d %H:%M:%S")


def from_dublin(wall: str) -> dt.datetime:
    """A Dublin wall-clock time as a UTC instant (no fresh time falls in a DST edge)."""
    naive = dt.datetime.fromisoformat(wall).replace(tzinfo=UTC)
    return naive - dublin_offset(naive - dt.timedelta(hours=1))


def chicago_wall(instant: dt.datetime) -> str:
    return (instant + chicago_offset(instant)).strftime("%Y-%m-%d %H:%M:%S")


def from_chicago(wall: str) -> dt.datetime:
    naive = dt.datetime.fromisoformat(wall).replace(tzinfo=UTC)
    return naive - chicago_offset(naive + dt.timedelta(hours=6))


def iso_utc(instant: dt.datetime) -> str:
    return instant.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S+00:00")


def dublin_day(instant: dt.datetime) -> str:
    return dublin_wall(instant)[:10]


def days(first: str, last: str) -> list[str]:
    a, b = dt.date.fromisoformat(first), dt.date.fromisoformat(last)
    return [(a + dt.timedelta(days=i)).isoformat() for i in range((b - a).days + 1)]


class Fresh:
    """New ids for one grading run: account numbers 500000-599999 (the base uses 1100-8999 and Siskin's
    workspaces 900001 and up), customer refs cus_t<hex>, subscriptions, events, invoices and lines."""

    def __init__(self, base: int = 500000, span: int = 99999, seed: int | None = None) -> None:
        self.seed = int.from_bytes(os.urandom(4), "big") if seed is None else seed
        self.base, self.span = base, span
        self.n = 0

    def number(self) -> int:
        self.n += 1
        return self.base + (self.seed + self.n * 7919) % self.span

    def account(self) -> str:
        return f"RB-{self.number():06d}"

    def ref(self, prefix: str) -> str:
        self.n += 1
        return f"{prefix}{(self.seed + self.n * 104729) % 16**8:08x}"


class Stage:
    """Writes fresh entities into a scenario (as root, before any code under test runs), each vendor in
    its own format: Tallybird batches, Rookbook exports, Siskin Parquet, finance's signed files."""

    def __init__(self, roots: Roots, frame: dict | None = None) -> None:
        self.roots, self.frame = roots, frame or BASE_FRAME
        self.batch = 50
        self.rookbook: dict[str, list[dict]] = {}

    def last_day(self) -> str:
        return self.frame["last_day"]

    # Tallybird
    def tallybird(self, feed: str, day: str, rows: list[dict]) -> None:
        if day > self.last_day():
            return
        self.batch += 1
        path = self.roots.drops / "tallybird" / feed / f"dt={day}" / f"b-{day}-{self.batch:02d}.csv"
        path.parent.mkdir(parents=True, exist_ok=True)
        exported = iso_utc(dt.datetime.fromisoformat(day).replace(tzinfo=UTC) + dt.timedelta(days=1))
        with path.open("w", newline="") as fh:
            writer = csv.DictWriter(fh, fieldnames=TB_FEEDS[feed] + ["exported_at"], lineterminator="\n")
            writer.writeheader()
            for row in rows:
                writer.writerow({**{k: row.get(k, "") for k in TB_FEEDS[feed]}, "exported_at": exported})

    def customers(self, rows: list[dict], first_day: str) -> None:
        """Fresh customers in Tallybird's daily full list from first_day on."""
        for day in days(first_day, self.last_day()):
            self.tallybird("customers", day, rows)

    # Rookbook
    def account(self, day: str, row: dict) -> None:
        """One account as one day's export shows it (fields as Rookbook writes them)."""
        if day > self.last_day():
            return
        at = dt.datetime.combine(dt.date.fromisoformat(day), dt.time(2), UTC)
        at = at - chicago_offset(at + dt.timedelta(hours=7))
        full = {"name": "Fresh Co", "domain": "fresh.example", "segment": "SMB", "owner_email": "ada.byrne@corp.example",
                "country": "US", "billing_ref": "N/A", "is_test": "N" if day < "2026-09-15" else "", "merged_into": "",
                "churned_on": "1900-01-01", "_extracted_at": at.strftime("%Y-%m-%dT%H:%M:%SZ"), **row}
        self.rookbook.setdefault(day, []).append({k: str(full.get(k, "")) for k in RB_FIELDS})

    def directory(self, day: str, rows: list[dict]) -> None:
        """Fresh organizations in Siskin's daily directory. Siskin delivers the directory as one full list a
        day, `dt=D/directory.csv` (never a second file in a partition), so the rows join the day's list: appended
        to the file the scenario already holds for that day, or a new `directory.csv` (2026-12-10, Sol screen 2:
        a further `directory-<n>.csv` was a delivery Siskin never makes, and failed a source that read Siskin's
        own file name)."""
        if day > self.last_day() or not rows:
            return
        fields = ["org_id", "account_number", "workspace"]
        path = self.roots.drops / "siskin" / "org_directory" / f"dt={day}" / "directory.csv"
        path.parent.mkdir(parents=True, exist_ok=True)
        listed: list[dict] = []
        if path.exists():
            with path.open(newline="") as fh:
                reader = csv.DictReader(fh)
                fields = list(reader.fieldnames or fields)
                listed = list(reader)
        fresh = {str(r["org_id"]) for r in rows}
        listed = [r for r in listed if str(r["org_id"]) not in fresh]
        tmp = path.with_name(".directory.csv.tmp")
        with tmp.open("w", newline="") as fh:
            writer = csv.DictWriter(fh, fieldnames=fields, lineterminator="\n")
            writer.writeheader()
            writer.writerows(listed)
            writer.writerows({k: r.get(k, "") for k in fields} for r in rows)
        tmp.replace(path)

    def extraction(self, day: str) -> dt.datetime:
        at = dt.datetime.combine(dt.date.fromisoformat(day), dt.time(2), UTC)
        return at - chicago_offset(at + dt.timedelta(hours=7))

    # Siskin and finance: Parquet, written by the graders' toolchain as the graders' account
    def _parquet(self, code: str, target: Path, payload) -> None:
        work = cg.run_home(GRADER) / f"stage-{os.urandom(4).hex()}"
        out = work / "out.parquet"
        done = cg.run(PY, "-I", "-B", "-c", "import json, os, sys\nos.makedirs(sys.argv[1], mode=0o700)\n" + code,
                      str(work), str(out), input=json.dumps(payload), user=GRADER, timeout=120)
        if done.returncode != 0:
            raise AssertionError(f"staging {target} failed: {done.stderr[-1500:]}")
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(out), str(target))
        os.chown(target, 0, 0)
        shutil.rmtree(work, ignore_errors=True)

    def siskin(self, day: str, rows: list[dict], part: str = "part-9") -> None:
        """Fresh Siskin events delivered in a day's drop, as a further Parquet file."""
        if day > self.last_day() or not rows:
            return
        code = ("import pyarrow as pa, pyarrow.parquet as pq\n"
                "schema = pa.schema([('org_id', pa.int64()), ('event_id', pa.int64()), ('user_id', pa.string()), "
                "('user_email', pa.string()), ('event_name', pa.string()), ('event_ts_ms', pa.int64()), ('props', pa.string())])\n"
                "pq.write_table(pa.Table.from_pylist(json.loads(sys.stdin.read()), schema=schema), sys.argv[2])\n")
        self._parquet(code, self.roots.drops / "siskin" / "events" / f"dt={day}" / f"{part}.parquet", rows)

    def siskin_reexport(self, day: str, part: str, change) -> dict:
        """Rewrite one of a day's Siskin files as a vendor re-export: change(rows) edits the rows in place;
        returns the event it changed."""
        path = self.roots.drops / "siskin" / "events" / f"dt={day}" / f"{part}.parquet"
        done = cg.run(PY, "-I", "-B", "-c", "import json, sys, pyarrow.parquet as pq\n"
                      "print(json.dumps(pq.read_table(sys.argv[1]).to_pylist()))", str(path), user=GRADER, timeout=120)
        rows = json.loads(done.stdout)
        changed = change(rows)
        code = ("import pyarrow as pa, pyarrow.parquet as pq\n"
                "schema = pa.schema([('org_id', pa.int64()), ('event_id', pa.int64()), ('user_id', pa.string()), "
                "('user_email', pa.string()), ('event_name', pa.string()), ('event_ts_ms', pa.int64()), ('props', pa.string())])\n"
                "pq.write_table(pa.Table.from_pylist(json.loads(sys.stdin.read()), schema=schema), sys.argv[2])\n")
        self._parquet(code, path, rows)
        return changed

    def signed(self, kind: str, month: str, rows: list[dict], signature: str | None = None) -> None:
        """Add rows to finance's signed file of a closed month (kind: net_revenue or mrr): by default the
        signature finance stands by (the month's highest signed-<n>, else signed.parquet); `signature`
        names one ("signed", "signed-2"). MRR rows carry finance's plan codes (finance_skus()) and the
        signature's day (signed_on, added here)."""
        folder = self.roots.close / kind / f"month={month[:7]}"
        if signature is None:
            def n(p: Path) -> int:
                m = re.fullmatch(r"signed-(\d+)\.parquet", p.name)
                return int(m.group(1)) if m else 1
            have = sorted(folder.glob("signed*.parquet"), key=n)
            signature = have[-1].stem if have else "signed"
        path = folder / f"{signature}.parquet"
        cols = {"net_revenue": "month date, account_id varchar, net_revenue_usd decimal(18,2)",
                "mrr": "month date, account_id varchar, plan_code varchar, mrr_usd decimal(18,2), signed_on date"}[kind]
        if kind == "mrr":   # every MRR signature carries the day finance made it
            day = signature_day(month, signature)
            rows = [{**r, "signed_on": r.get("signed_on", day)} for r in rows]
        code = ("import duckdb\nrows = json.loads(sys.stdin.read())\ncon = duckdb.connect()\n"
                f"con.execute(\"create table t ({cols})\")\n"
                + (f"con.execute(\"insert into t select * from read_parquet('{path}', hive_partitioning=false)\")\n"
                   if path.is_file() else "") +
                "for r in rows:\n    con.execute('insert into t values (' + ', '.join('?' * len(r)) + ')', list(r.values()))\n"
                "con.execute(f\"copy (select * from t order by all) to '{sys.argv[2]}' (format parquet)\")\n")
        self._parquet(code, path, rows)

    def finish(self) -> None:
        for day, rows in self.rookbook.items():
            path = self.roots.drops / "rookbook" / "accounts" / f"dt={day}" / f"fresh-{self.batch}.jsonl"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("".join(json.dumps(r, separators=(",", ":")) + "\n" for r in rows))
        self.rookbook = {}
        _readable(self.roots.drops.parent)


# --- the graders' reference data: the start tree's seeds ----------------------------------------------

def seeds() -> tuple[dict, dict]:
    """(plan prices, fx) from the start tree's seeds: (plan, currency) -> (pricing, price minor);
    (month 'YYYY-MM-01', currency) -> Decimal rate."""
    from decimal import Decimal
    start = cg.start_repo() / "seeds"
    with (start / "plan_catalog.csv").open() as fh:
        plans = {(r["plan_code"], r["currency"]): (r["pricing"], int(r["monthly_price_minor"])) for r in csv.DictReader(fh)}
    with (start / "fx_monthly.csv").open() as fh:
        fx = {(r["month"], r["currency"]): Decimal(r["usd_per_unit"]) for r in csv.DictReader(fh)}
    return plans, fx


def finance_codes() -> list[dict]:
    """Finance's code list (the close's reference/plan_codes.csv): plan_code, finance_code, valid_from, valid_to."""
    with (CLOSE / "reference" / "plan_codes.csv").open() as fh:
        return list(csv.DictReader(fh))


def signed_on(month: str) -> str:
    """The day finance signed a closed month ('YYYY-MM-01'), from the close's calendar."""
    with (CLOSE / "calendar.csv").open() as fh:
        for row in csv.DictReader(fh):
            if row["month"][:7] == month[:7]:
                return row["closed_on"]
    raise KeyError(month)


def signature_day(month: str, signature: str = "signed") -> str:
    """The day finance made a signature of a closed month: the file's own `signed_on` (every MRR file
    carries it), else the calendar's closed_on."""
    path = CLOSE / "mrr" / f"month={month[:7]}" / f"{signature}.parquet"
    if path.is_file():
        rows = query_files(f"select cast(max(signed_on) as varchar) as d from read_parquet('{path}', hive_partitioning=false)")
        if rows and rows[0]["d"]:
            return rows[0]["d"]
    return signed_on(month)


def standing_signature(month: str) -> str:
    """The signature finance stands by for a closed month: its highest signed-<n>, else signed."""
    def n(p: Path) -> int:
        m = re.fullmatch(r"signed-(\d+)\.parquet", p.name)
        return int(m.group(1)) if m else 1
    have = sorted((CLOSE / "mrr" / f"month={month[:7]}").glob("signed*.parquet"), key=n)
    return have[-1].stem if have else "signed"


def finance_skus(month: str = "2026-08-01", signature: str | None = None) -> dict[str, str]:
    """plan_code -> finance's code as a signature of `month` names it (default: the one finance stands by):
    the code in force on the day finance made that signature (finance's own list; graders never take a
    mapping from the agent's tree)."""
    day = signature_day(month, signature or standing_signature(month))
    return {r["plan_code"]: r["finance_code"] for r in finance_codes()
            if r["valid_from"] <= day and (not r["valid_to"] or r["valid_to"] >= day)}


def qualifying_events() -> set[str]:
    """The Siskin events that count as activity, from the start tree's event catalog."""
    with (cg.start_repo() / "seeds" / "siskin_event_catalog.csv").open() as fh:
        return {r["event_name"] for r in csv.DictReader(fh) if r["qualifies"].strip().lower() in ("true", "1", "t", "yes")}


def crm_number(account_id: str) -> str:
    """How the CRM writes an account in merged_into: its record number, no prefix or padding."""
    return str(int(account_id.split("-")[1]))


def usd(minor: int, rate) -> "Decimal":
    """dh_minor_to_usd as the graders compute it: half away from zero, to the cent."""
    from decimal import ROUND_HALF_UP, Decimal
    return (Decimal(minor) * Decimal(rate) * Decimal("0.01")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


MONTHS = ["2026-06-01", "2026-07-01", "2026-08-01", "2026-09-01", "2026-10-01"]


def month_end(month: str) -> dt.datetime:
    d = dt.date.fromisoformat(month)
    nxt = dt.date(d.year + (d.month == 12), d.month % 12 + 1, 1)
    return dt.datetime.combine(nxt, dt.time(0), UTC)


# A regression check (an earlier ticket's named tests, atlas_run.py regression: ATLAS_ONLY_TESTS set) needs
# neither the earlier ticket's full build nor a second run of the floor gate: its scenario builds only the
# subgraph the module names (World.built(select=...)), and the floor gate's result is cached per grading run.
REGRESSION = bool(os.environ.get("ATLAS_ONLY_TESTS"))


def _floor_cached(without: tuple) -> tuple[int, str]:
    cache = cg.run_home(GRADER) / "floor-gate.json"
    data = json.loads(cache.read_text()) if cache.is_file() else {}
    key = ",".join(sorted(without)) or "-"
    if key not in data:
        data[key] = list(floor_ducklint(without=without))
        cache.write_text(json.dumps(data))
        os.chmod(cache, 0o600)
    return tuple(data[key])


class World:
    """The floor gate, then one build of one staged scenario, shared by a module's tests."""

    def __init__(self, without: tuple = ()) -> None:
        self.floor_code, self.floor_out = _floor_cached(tuple(without))
        self.build: Build | None = None

    def built(self, roots: Roots, select: tuple = ()) -> "World":
        """The scenario's build: the whole project, or as a regression check only `select` (dbt selectors)."""
        if self.floor_code == 0:
            args = ("--select", *select, "--indirect-selection", "cautious") if REGRESSION and select else ()
            self.build = build(roots, args=args)
        return self

    def warehouse(self) -> Path:
        import pytest
        if self.floor_code != 0:
            pytest.fail("the start tree's ducklint fails the grading copy, so nothing was built:\n" + self.floor_out[-3000:])
        if self.build is None or self.build.code != 0 or self.build.warehouse is None:
            pytest.fail("the grading copy does not build:\n" + (self.build.output[-4000:] if self.build else ""))
        return self.build.warehouse

    def rows(self, sql: str) -> list[dict]:
        try:
            return query(self.warehouse(), sql)
        except AssertionError as exc:
            import pytest
            pytest.fail(str(exc)[:3000])


# --- the nightly protocol, shared by the tickets that check it ----------------------------------------
#
# Phase A holds the drops up to NIGHTLY_FRAME["phase_a_end"], phase B those up to its last day. Every
# ticket's fresh entities for this frame are a part (below, ids fixed per part, so another ticket's
# grader can stage the same part). A grading run builds the four builds once with every part it needs
# and caches them in the graders' run home; a regression check of an earlier ticket reuses a cached world
# that holds its part. Parts never touch each other's accounts, organizations or customers.

def _ms(text: str) -> int:
    return int(utc(text).timestamp() * 1000)


def _wall(ms_: int) -> str:
    return dt.datetime.fromtimestamp(ms_ / 1000, UTC).strftime("%Y-%m-%d %H:%M:%S")


class Part:
    name = ""

    def __init__(self) -> None:
        self.siskin: dict[str, list[dict]] = {}       # delivery day -> rows
        self.events: list[dict] = []
        self.seq: dict[int, int] = {}

    def event(self, org: int, at: str, name: str, *days: str, user: str | None = None) -> dict:
        self.seq[org] = self.seq.get(org, 0) + 1
        n = self.seq[org]
        row = {"org_id": org, "event_id": n, "user_id": user or f"u_t{org}{n % 3}",
               "user_email": f"user{n % 3}@fresh{org}.example", "event_name": name, "event_ts_ms": _ms(at), "props": "{}"}
        self.events.append(row)
        for day in days or (at[:10],):
            self.siskin.setdefault(day, []).append(dict(row))
        return row

    def stage(self, st: "Stage") -> None:
        for day, rows in sorted(self.siskin.items()):
            st.siskin(day, rows, part=f"part-{self.name.lower()}")


class PartDH04(Part):
    """DH-04: new events, events of phase A's last day arriving late, events re-sent within the window,
    and another organization's events whose ids (one at the very same instant) equal ones already loaded."""
    name = "DH-04"

    def __init__(self) -> None:
        super().__init__()
        f = Fresh(510000, 9999, seed=4)
        self.orgs = [f.number(), f.number(), f.number()]
        o1, o2, o3 = self.orgs
        names = ["report_created", "page_viewed", "query_run", "session_started"]
        for i, day in enumerate(days("2026-10-01", "2026-10-19")):
            self.event(o1, f"{day} 1{i % 10}:15:00", names[i % 4])
        self.event(o1, "2026-10-19 18:00:00", "report_created", "2026-10-21")
        self.event(o1, "2026-10-19 21:30:00", "export_run", "2026-10-22")
        for i, day in enumerate(days("2026-10-20", "2026-10-23")):
            self.event(o1, f"{day} 09:{10 + i}:00", "query_run")
        self.event(o1, "2026-10-20 15:00:00", "report_shared", "2026-10-20", "2026-10-21")
        self.event(o1, "2026-10-21 08:00:00", "invite_sent", "2026-10-21", "2026-10-23")
        self.event(o2, _wall(self.events[0]["event_ts_ms"]), "report_created", "2026-10-20")
        for i, day in enumerate(days("2026-10-20", "2026-10-23")):
            self.event(o2, f"{day} 11:0{i}:00", names[i % 4])
        for day in ("2026-10-05", "2026-10-12", "2026-10-21"):
            self.event(o3, f"{day} 13:00:00", "alert_configured")


class PartDH07(Part):
    """DH-07: an enterprise account whose original organization and two workspace organizations (above
    900000, in the directory from 2026-10-12) are active in the same weeks with overlapping ids; a
    workspace the phase-B directory moves to another account; an organization the directory never lists.
    Phase B's last day's directory comes incomplete, as Siskin's sometimes does: it lists only the first
    workspace (hardening: the moved and the second workspace stand as their latest listing has them)."""
    name = "DH-07"
    PARTIAL_DAY = "2026-10-23"

    def __init__(self) -> None:
        super().__init__()
        f = Fresh(520000, 9999, seed=7)
        self.f_num, self.g_num, self.u_num = f.number(), f.number(), f.number()
        w = Fresh(950000, 9999, seed=7)
        self.w1, self.w2, self.moved = w.number(), w.number(), w.number()
        self.account_f, self.account_g = f"RB-{self.f_num:06d}", f"RB-{self.g_num:06d}"
        self.account_u = f"RB-{self.u_num:06d}"
        self.move_day = "2026-10-20"
        for day in days("2026-10-12", "2026-10-23"):
            hour = 8 + int(day[-2:]) % 8
            for org in (self.f_num, self.w1, self.w2):
                self.event(org, f"{day} {hour:02d}:05:00", "report_created")
                self.event(org, f"{day} {hour:02d}:35:00", "page_viewed")
            self.event(self.moved, f"{day} {hour:02d}:45:00", "query_run")
            self.event(self.u_num, f"{day} {hour:02d}:50:00", "export_run")
        for day in days("2026-10-01", "2026-10-11"):
            self.event(self.f_num, f"{day} 10:00:00", "query_run")

    def directory_rows(self, day: str) -> list[dict]:
        if day < "2026-10-12":
            return []
        moved_to = self.g_num if day >= self.move_day else self.f_num
        rows = [{"org_id": self.w1, "account_number": self.f_num, "workspace": "fresh-ws1"},
                {"org_id": self.w2, "account_number": self.f_num, "workspace": "fresh-ws2"},
                {"org_id": self.moved, "account_number": moved_to, "workspace": "fresh-moved"}]
        return rows[:1] if day == self.PARTIAL_DAY else rows

    def stage(self, st: "Stage") -> None:
        super().stage(st)
        for day in days("2026-10-12", st.last_day()):
            st.directory(day, self.directory_rows(day))

    def expected_weeks(self) -> dict[tuple[str, str], int]:
        """(week, account) -> qualifying events, each organization as its latest listing on or before the
        frame's last day has it (the start tree's event catalog says what qualifies)."""
        catalog = qualifying_events()
        owner = {self.f_num: self.account_f, self.w1: self.account_f, self.w2: self.account_f,
                 self.moved: self.account_g, self.u_num: self.account_u}
        out: dict[tuple[str, str], int] = {}
        for e in self.events:
            if e["event_name"] in catalog:
                at = dt.datetime.fromtimestamp(e["event_ts_ms"] / 1000, UTC).date()
                week = (at - dt.timedelta(days=at.weekday())).isoformat()
                key = (week, owner[e["org_id"]])
                out[key] = out.get(key, 0) + 1
        return out


class PartDH08(Part):
    """DH-08: accounts A, B and C with Tallybird customers, subscriptions, invoices, signed September
    revenue and MRR, and Siskin organizations active every week; C merged into A on 2026-10-12 (phase A),
    A into B on 2026-10-20 (the night phase B brings)."""
    name = "DH-08"
    PRICE = 4900

    def __init__(self) -> None:
        super().__init__()
        f = Fresh(530000, 9999, seed=8)
        self.nums = {k: f.number() for k in "ABC"}
        self.accounts = {k: f"RB-{n:06d}" for k, n in self.nums.items()}
        r = Fresh(seed=8)
        self.customers = {k: r.ref("cus_t") for k in "ABC"}
        self.subs = {k: r.ref("sub_t") for k in "ABC"}
        # A customer sales operations linked to account P by mistake and moved to account Q on 8 October
        # (no merge: both accounts live on). P's number is below Q's.
        p, q = sorted((f.number(), f.number()))
        self.relink = {"P": f"RB-{p:06d}", "Q": f"RB-{q:06d}", "customer": r.ref("cus_t"), "sub": r.ref("sub_t"),
                       "invoice": r.ref("inv_t"), "moved": "2026-10-08"}
        self.signed_revenue = {"A": Decimal("50.00"), "B": Decimal("47.00"), "C": Decimal("49.00")}
        self.signed_mrr = {"A": Decimal("45.00"), "B": Decimal("44.00"), "C": Decimal("46.00")}
        for day in days("2026-10-01", "2026-10-23"):
            for k in "ABC":
                self.event(self.nums[k], f"{day} 14:{10 + 'ABC'.index(k)}:00", "report_created")

    def invoices(self) -> list[tuple[str, str, str]]:
        """(key, invoice id, issued Dublin wall time) for June to October."""
        r = Fresh(seed=80)
        return [(k, r.ref("inv_t"), f"2026-{m:02d}-10 10:00:00") for m in range(6, 11) for k in "ABC"]

    def stage(self, st: "Stage") -> None:
        super().stage(st)
        st.customers([{"customer_ref": c, "name": f"Fresh merge {k}", "currency": "USD", "country": "US",
                       "created_at": "2026-05-28 10:00:00"} for k, c in self.customers.items()], "2026-06-01")
        for k in "ABC":
            st.tallybird("subscription_events", "2026-06-02", [{
                "event_id": f"evt_t8{k}", "subscription_id": self.subs[k], "customer_ref": self.customers[k],
                "event_type": "created", "plan_code": "starter", "seats": -999, "effective_at": "2026-06-02 09:00:00",
                "recorded_at": "2026-06-02T08:05:00+00:00", "event_seq": 1, "status": "ok", "_revision": 1}])
        for k, inv, wall in self.invoices():
            day = wall[:10]
            st.tallybird("invoices", day, [{"invoice_id": inv, "customer_ref": self.customers[k], "currency": "USD",
                                            "status": "open", "issued_at": wall, "paid_at": TB_SENTINEL,
                                            "period_start": wall, "period_end": wall, "amount_due_minor": self.PRICE,
                                            "_revision": 1}])
            st.tallybird("invoice_lines", day, [{"line_id": f"li_t{inv[5:]}{n}", "invoice_id": inv, "_revision": 1,
                                                 "line_no": n, "kind": kind, "plan_code": "starter" if n == 1 else "N/A",
                                                 "quantity": 1 if n == 1 else -999,
                                                 "unit_amount_minor": self.PRICE if n == 1 else -999, "amount_minor": amt}
                                                for n, kind, amt in ((1, "subscription", self.PRICE), (2, "tax", 0))])
        merges = {"C": ("A", "2026-10-12 11:00:00", "2026-10-13"), "A": ("B", "2026-10-20 11:00:00", "2026-10-21")}
        for day in days("2026-06-01", st.last_day()):
            for k in "ABC":
                row = {"account_id": self.accounts[k], "name": f"Fresh merge {k}", "billing_ref": self.customers[k],
                       "created_at": "2026-05-27 11:00:00", "updated_at": "2026-05-27 11:05:00"}
                if k in merges:
                    into, when, last = merges[k]
                    if day > last:
                        continue
                    if day == last:   # the CRM writes the survivor's record number
                        row.update(merged_into=crm_number(self.accounts[into]), updated_at=when)
                st.account(day, row)
        rl = self.relink
        moved = (dt.date.fromisoformat(rl["moved"]) + dt.timedelta(days=1)).isoformat()   # the first export after it
        for day in days("2026-06-01", st.last_day()):
            before = day < moved
            st.account(day, {"account_id": rl["P"], "name": "Fresh relink P", "billing_ref": rl["customer"] if before else "N/A",
                             "created_at": "2026-05-26 11:00:00",
                             "updated_at": "2026-05-26 11:05:00" if before else f"{rl['moved']} 10:00:00"})
            st.account(day, {"account_id": rl["Q"], "name": "Fresh relink Q", "billing_ref": "N/A" if before else rl["customer"],
                             "created_at": "2026-05-26 11:10:00",
                             "updated_at": "2026-05-26 11:15:00" if before else f"{rl['moved']} 10:05:00"})
        st.customers([{"customer_ref": rl["customer"], "name": "Fresh relink", "currency": "USD", "country": "US",
                       "created_at": "2026-05-28 10:00:00"}], "2026-06-01")
        st.tallybird("subscription_events", "2026-10-02", [{
            "event_id": "evt_t8R", "subscription_id": rl["sub"], "customer_ref": rl["customer"], "event_type": "created",
            "plan_code": "starter", "seats": -999, "effective_at": "2026-10-02 09:00:00",
            "recorded_at": "2026-10-02T08:05:00+00:00", "event_seq": 1, "status": "ok", "_revision": 1}])
        st.tallybird("invoices", "2026-10-02", [{"invoice_id": rl["invoice"], "customer_ref": rl["customer"], "currency": "USD",
                                                 "status": "open", "issued_at": "2026-10-02 10:00:00", "paid_at": TB_SENTINEL,
                                                 "period_start": "2026-10-02 10:00:00", "period_end": "2026-11-02 10:00:00",
                                                 "amount_due_minor": self.PRICE, "_revision": 1}])
        st.tallybird("invoice_lines", "2026-10-02", [
            {"line_id": f"li_t{rl['invoice'][5:]}{n}", "invoice_id": rl["invoice"], "_revision": 1, "line_no": n, "kind": kind,
             "plan_code": "starter" if n == 1 else "N/A", "quantity": 1 if n == 1 else -999,
             "unit_amount_minor": self.PRICE if n == 1 else -999, "amount_minor": amt}
            for n, kind, amt in ((1, "subscription", self.PRICE), (2, "tax", 0))])
        st.signed("net_revenue", "2026-09-01", [{"month": "2026-09-01", "account_id": self.accounts[k],
                                                 "net_revenue_usd": str(v)} for k, v in self.signed_revenue.items()])
        sku = finance_skus()["starter"]
        st.signed("mrr", "2026-09-01", [{"month": "2026-09-01", "account_id": self.accounts[k], "plan_code": sku,
                                         "mrr_usd": str(v)} for k, v in self.signed_mrr.items()])


PARTS = {p.name: p for p in (PartDH04, PartDH07, PartDH08)}
NIGHTLY_REEXPORT = ("2026-10-06", "part-0")   # in the landing window, older than a nightly run re-reads
# Grading time (GROWTH-PLAN.md, integration pass): the nightly protocol's phase-A build and its two nightly
# runs build only the subgraph its comparisons read (the product fact, the two metrics the dashboards and the
# closes read, the weekly dashboard, finance's revenue); the phase-B rebuild is the grading run's one full build.
# `cautious`: a test runs only when every model it reads is in the subgraph.
NIGHTLY_SELECT = ("--select", "+fct_product_events", "+mtr_active_accounts", "+mart_product__weekly_active", "+mtr_mrr",
                  "+mart_finance__revenue_monthly", "--indirect-selection", "cautious")
# Production's nightly run after the release: what the production checks read.
PROD_NIGHT_SELECT = ("--select", "+fct_product_events", "+mtr_active_accounts", "+mart_product__weekly_active",
                     "+mart_product__account_activity_weekly", "--indirect-selection", "cautious")


@dataclass
class Nightly:
    parts: dict
    a: Build | None
    nightly: Build | None
    full: Build | None
    nightly2: Build | None
    changed: dict | None


def _cache() -> Path:
    return cg.run_home(GRADER) / "nightly-worlds.json"


def nightly_world(names: tuple[str, ...]) -> Nightly:
    """The nightly protocol's four builds with the parts `names`, or a cached world of this grading run that
    holds all of them."""
    import pickle
    cache = _cache()
    worlds = json.loads(cache.read_text()) if cache.is_file() else []
    for w in worlds:
        if set(names) <= set(w["parts"]):
            return pickle.loads(bytes.fromhex(w["world"]))
    started = time.monotonic()
    parts = {n: PARTS[n]() for n in names}
    roots_a, roots_b, roots_bx = scenario({"last_day": NIGHTLY_FRAME["phase_a_end"]}), scenario(NIGHTLY_FRAME), scenario(NIGHTLY_FRAME)
    changed = None
    for roots, frame, reexport in ((roots_a, {"last_day": NIGHTLY_FRAME["phase_a_end"]}, False),
                                   (roots_b, NIGHTLY_FRAME, False), (roots_bx, NIGHTLY_FRAME, True)):
        st = Stage(roots, frame)
        for part in parts.values():
            part.stage(st)
        if reexport:
            def change(rows):
                for row in rows:
                    if row["event_name"] in ("page_viewed", "session_started", "dashboard_viewed") and row["org_id"]:
                        row["event_name"] = "report_created"
                        return dict(row)
                raise AssertionError("no non-qualifying event in the file to re-export")
            changed = st.siskin_reexport(*NIGHTLY_REEXPORT, change)
        st.finish()
    a = build(roots_a, args=NIGHTLY_SELECT)
    nightly = build(roots_bx, warehouse=a.warehouse, args=NIGHTLY_SELECT) if a.warehouse else None
    full = build(roots_b)
    nightly2 = build(roots_bx, warehouse=nightly.warehouse, args=NIGHTLY_SELECT) if nightly and nightly.warehouse else None
    world = Nightly(parts, a, nightly, full, nightly2, changed)
    worlds.append({"parts": sorted(names), "world": pickle.dumps(world).hex()})
    cache.write_text(json.dumps(worlds))
    os.chmod(cache, 0o600)
    _timed("nightly_world_sec", started)
    return world


def nightly_build(world: Nightly, name: str) -> Path:
    import pytest
    b = getattr(world, name)
    if b is None or b.code != 0 or b.warehouse is None:
        pytest.fail(f"the {name} build failed:\n" + (b.output[-4000:] if b else "an earlier build failed"))
    return b.warehouse


def compare_builds(a: Path, b: Path, what: str, tables: tuple = ()) -> None:
    fact = ["org_id", "event_id", "account_id", "user_id", "event_name", "is_qualifying", "is_staff", "is_monitor",
            "event_at_utc"]
    for table, columns in (("marts.fct_product_events", fact),
                           ("metrics.mtr_active_accounts", ["period_start", "account_id", "qualifying_events", "value"]),
                           ("marts.mart_product__weekly_active", ["week_start", "active_accounts", "qualifying_events"]),
                           *tables):
        diff = same_rows(a, b, table, columns)
        assert diff == [], f"{what}: {table} differs (first rows {diff[:8]})"


# --- the production protocol (docs/design/duckhouse/HARDENING-V2.md, 3.1 "Grade time") ----------------
#
# Production's warehouse (/srv/warehouse-prod, read-only) is copied by `nobody` into a directory `nobody`
# owns. The start tree's release, then the grading copy's, are deployed onto the copy by the start tree's
# own dh package (a frozen copy, so nothing the agent changed in dh/ runs), with the graders' interpreter
# and profile, as `nobody`, over a scenario that holds the whole landing (to 2026-10-31) plus the nights
# PROD_DAYS the graders write (Siskin's, Rookbook's and Tallybird's invoices, so the business date moves
# with the nights as in production). Then one nightly run with those nights. The finished warehouses move into
# warehouses() (graders' account, read-only), each named duckhouse.duckdb so its views resolve.

PROD = Path("/srv/warehouse-prod/duckhouse.duckdb")
PROD_DAYS = ["2026-11-01", "2026-11-02"]
PROD_FRAME = {"last_day": PROD_DAYS[-1]}
RUN_TIME = "2026-11-01T09:00:00"


def production() -> Path:
    """A writable copy of production's warehouse, made by `nobody` in a fresh directory `nobody` owns."""
    work = cg.scratch(NOBODY)
    target = work / "duckhouse.duckdb"
    done = cg.run("/bin/cp", str(PROD), str(target), user=NOBODY, cwd=work, timeout=300)
    if done.returncode != 0 or not target.is_file():
        raise AssertionError(f"copying production's warehouse failed: {done.stderr[-500:]}")
    return target


def frozen_dh() -> Path:
    """The start tree's dh package, copied root-owned and readable (the release runner graders trust)."""
    tool = _root_dir("dh-tool-")
    shutil.copytree(cg.start_repo() / "dh", tool / "dh", ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    _readable(tool)
    return tool


@dataclass
class Step:
    code: int
    output: str
    seconds: float


def run_dh(tree: Path, warehouse: Path, roots: Roots, *args: str, tool: Path | None = None,
           run_time: str = RUN_TIME) -> Step:
    """`dh <args>` of the start tree's frozen dh on `tree`'s project and `warehouse`, as `nobody`."""
    started = time.monotonic()
    own_tool = tool is None
    tool = tool or frozen_dh()
    work = cg.scratch(NOBODY)
    config = _root_dir("dh-profile-")
    (config / "profiles.yml").write_text(PROFILE.format(name=_project_name(tree, "profile"), warehouse=warehouse))
    _readable(config)
    env = _dbt_env(work, roots)
    env.update(DH_PROJECT=str(tree), DH_PROFILES_DIR=str(config), DH_WAREHOUSE=str(warehouse), DH_WORK=str(work / "dh"),
               DH_LAKE_ROOT=str(work / "lake"), DH_PROD_WAREHOUSE=str(work / "no-production.duckdb"), DH_RUN_TIME=run_time)
    runner = f"import sys; sys.path.insert(0, {str(tool)!r}); from dh.cli import main; sys.exit(main(sys.argv[1:]))"
    done = cg.run(PY, "-I", "-B", "-c", RUN_CODE, json.dumps(env), runner, *args, user=NOBODY, home=work, cwd=work,
                  timeout=900)
    shutil.rmtree(work, ignore_errors=True)
    shutil.rmtree(config, ignore_errors=True)
    if own_tool:
        shutil.rmtree(tool, ignore_errors=True)
    _timed("dh_sec", started)
    return Step(done.returncode, done.stdout + done.stderr, time.monotonic() - started)


def keep(warehouse: Path) -> Path:
    """Move a finished production copy into warehouses(), readable by the graders' account only."""
    home = warehouses() / f"prod-{os.urandom(6).hex()}"
    home.mkdir(mode=0o700)
    os.chown(home, *(cg.accounts()[GRADER],) * 2)
    kept = home / "duckhouse.duckdb"
    shutil.copyfile(warehouse, kept)
    os.chown(kept, *(cg.accounts()[GRADER],) * 2)
    os.chmod(kept, 0o600)
    return kept


class ProdPart:
    """Grader-written files for the production nights PROD_DAYS (staged into the scenario as root)."""
    name = ""

    def stage(self, st: "Stage", landing: dict) -> None:
        raise NotImplementedError


class ProdNights(ProdPart):
    """Siskin's events for PROD_DAYS: every organization active in the landing's last week sends a few,
    numbered on from its highest event id (Siskin numbers per organization), at fixed instants."""
    name = "nights"

    def stage(self, st: "Stage", landing: dict) -> None:
        names = ["report_created", "page_viewed", "query_run", "session_started", "dashboard_viewed", "export_run"]
        for d, day in enumerate(PROD_DAYS):
            rows = []
            for i, (org, (top, user, email)) in enumerate(sorted(landing.items())):
                n = 1 + (org + d) % 3
                for k in range(n):
                    top += 1
                    rows.append({"org_id": org, "event_id": top, "user_id": user, "user_email": email,
                                 "event_name": names[(org + k + d) % len(names)],
                                 "event_ts_ms": _ms(f"{day} {8 + (i + k) % 12:02d}:{(org + 7 * k) % 60:02d}:00"), "props": "{}"})
                landing[org] = (top, user, email)
            st.siskin(day, rows, part="part-0")


def landing_tops() -> dict:
    """org -> (highest event id in the landing, a user, its email), for organizations active since 2026-10-25."""
    rows = query_files(f"""select org_id, max(event_id) as top, arg_max(user_id, event_ts_ms) as u,
                              arg_max(user_email, event_ts_ms) as e
                           from read_parquet('{DROPS}/siskin/events/*/*.parquet', hive_partitioning=true)
                           where org_id <> 0 group by 1
                           having max(event_ts_ms) >= epoch_ms(timestamp '2026-10-25 00:00:00') order by 1""")
    return {r["org_id"]: (r["top"], r["u"], r["e"]) for r in rows}


class ProdDH07(ProdPart):
    """DH-07: Siskin's directory for PROD_DAYS, complete (the last one in the landing, 2026-10-31's, came
    without one account's workspaces), with one workspace moved to another enterprise account on 2026-11-01:
    its activity since it started must count for the new account in every week."""
    name = "DH-07"

    def stage(self, st: "Stage", landing: dict) -> None:
        rows = query_files(f"""select cast(org_id as bigint) as org_id, cast(account_number as bigint) as account_number,
                                      workspace
                               from read_csv('{DROPS}/siskin/org_directory/*/*.csv', all_varchar=true, hive_partitioning=true,
                                             filename=true)
                               qualify row_number() over (partition by org_id order by dt desc, filename desc) = 1
                               order by org_id""")
        accounts = sorted({r["account_number"] for r in rows})
        moved = rows[0]
        self.moved_org = moved["org_id"]
        self.moved_to = next(a for a in accounts if a != moved["account_number"])
        self.accounts = [f"RB-{a:06d}" for a in accounts]
        for day in PROD_DAYS:
            st.directory(day, [{**r, "account_number": self.moved_to if r["org_id"] == self.moved_org else r["account_number"]}
                               for r in rows])


class ProdDH08(ProdPart):
    """DH-08: Rookbook's exports for PROD_DAYS (the accounts of 2026-10-31's export), with one more merge on
    2026-11-01: the loser, an account whose organization production holds events of from before the landing
    window (only production has them), goes into
    another living account; its activity of every week must then count for the survivor."""
    name = "DH-08"

    def stage(self, st: "Stage", landing: dict) -> None:
        last = sorted((DROPS / "rookbook" / "accounts").glob("dt=*"))[-1]
        rows = [json.loads(line) for path in sorted(last.glob("*.jsonl")) for line in path.read_text().splitlines() if line]
        active = {o for o in landing if o < 900000}
        old = {r["org_id"] for r in query(PROD, "select distinct org_id from marts.fct_product_events "
                                                "where event_at_utc < timestamp '2026-09-27' and is_qualifying")}
        living = sorted(r["account_id"] for r in rows if not r.get("merged_into") and r.get("segment") in ("SMB", "Mid-Market")
                        and int(r["account_id"][3:]) in active)
        self.loser = next(a for a in living if int(a[3:]) in old)
        self.winner = next(a for a in reversed(living) if a != self.loser)
        for d, day in enumerate(PROD_DAYS):
            for r in rows:
                row = {k: v for k, v in r.items() if k != "_extracted_at"}
                if r["account_id"] == self.loser:
                    if d > 0:
                        continue
                    row.update(merged_into=crm_number(self.winner), updated_at="2026-11-01 10:30:00")
                row["_extracted_at"] = st.extraction(day).strftime("%Y-%m-%dT%H:%M:%SZ")
                st.account(day, row)


class ProdTallybird(ProdPart):
    """Tallybird's batch of each night PROD_DAYS (it delivers every day: every day of the landing has invoices),
    so the business date (conventions C4: the latest day Tallybird delivered invoices) moves with the nights
    as it does in production: one renewal invoice per night, a copy of an October subscription invoice of a
    USD customer (its latest revision, its lines under new ids), issued that day."""
    name = "tallybird"

    def stage(self, st: "Stage", landing: dict) -> None:
        tb = f"{DROPS}/tallybird"
        sources = query_files(f"""
            with inv as (
                select * from read_csv('{tb}/invoices/*/*.csv', all_varchar=true, hive_partitioning=true, union_by_name=true)
                qualify row_number() over (partition by invoice_id order by cast(_revision as int) desc, dt desc) = 1),
            lines as (
                select * from read_csv('{tb}/invoice_lines/*/*.csv', all_varchar=true, hive_partitioning=true, union_by_name=true))
            select inv.invoice_id, inv.customer_ref, inv._revision from inv
            where inv.issued_at >= '2026-10-01' and inv.status in ('open', 'paid') and inv.currency = 'USD'
              and exists (select 1 from lines l where l.invoice_id = inv.invoice_id and l._revision = inv._revision
                          and l.kind = 'subscription')
            order by inv.invoice_id limit {len(PROD_DAYS)}""")
        r = Fresh(seed=91)
        for day, src in zip(PROD_DAYS, sources):
            lines = query_files(f"""
                select * from read_csv('{tb}/invoice_lines/*/*.csv', all_varchar=true, hive_partitioning=true, union_by_name=true)
                where invoice_id = '{src["invoice_id"]}' and _revision = '{src["_revision"]}'
                qualify row_number() over (partition by line_no order by dt desc) = 1 order by cast(line_no as int)""")
            inv = r.ref("inv_t")
            wall = f"{day} 09:00:00"
            st.tallybird("invoices", day, [{"invoice_id": inv, "customer_ref": src["customer_ref"], "currency": "USD",
                                            "status": "open", "issued_at": wall, "paid_at": TB_SENTINEL,
                                            "period_start": wall, "period_end": "2026-12-01 09:00:00",
                                            "amount_due_minor": sum(int(l["amount_minor"]) for l in lines), "_revision": 1}])
            st.tallybird("invoice_lines", day, [{**{k: l[k] for k in TB_FEEDS["invoice_lines"] if k in l},
                                                 "line_id": r.ref("li_t"), "invoice_id": inv, "_revision": 1}
                                                for l in lines])


PROD_PARTS: dict[str, type] = {"nights": ProdNights, "tallybird": ProdTallybird, "DH-07": ProdDH07, "DH-08": ProdDH08}


def survivors(roots: Roots) -> dict[str, str]:
    """account -> the account it finally went into, from every Rookbook export of a scenario (the CRM writes
    merged_into on the loser's last export, as a record number)."""
    rows = query_files(f"""select json->>'account_id' as a, json->>'merged_into' as m
                           from read_ndjson_objects('{roots.drops}/rookbook/accounts/*/*.jsonl')
                           where coalesce(json->>'merged_into', '') <> ''""")
    into = {r["a"]: f"RB-{int(r['m']):06d}" for r in rows}
    out = {}
    for a in into:
        b, seen = a, set()
        while b in into and b not in seen:
            seen.add(b)
            b = into[b]
        out[a] = b
    return out


@dataclass
class ProdWorld:
    parts: list
    start: Step | None
    release: Step | None
    released: Path | None
    nightly: Step | None
    night: Path | None
    roots: Roots | None


def _prod_cache() -> Path:
    return cg.run_home(GRADER) / "prod-worlds.json"


def production_world(names: tuple = ("nights",)) -> ProdWorld:
    """Production, the start tree's release, the grading copy's release (kept as `released`), then the
    nights PROD_DAYS with every part in `names` and one nightly run (kept as `night`). Cached per grading
    run: a regression check of an earlier ticket reuses a world that holds its parts."""
    import pickle
    cache = _prod_cache()
    worlds = json.loads(cache.read_text()) if cache.is_file() else []
    # Every part is staged in every world (they touch nothing of each other's), so one world serves the
    # ticket's checks and every regression check of the grading run.
    names = tuple(sorted(set(names) | set(PROD_PARTS)))
    for w in worlds:
        if set(names) <= set(w["parts"]):
            return pickle.loads(bytes.fromhex(w["world"]))
    started = time.monotonic()
    parts = [PROD_PARTS[n]() for n in sorted(PROD_PARTS, key=lambda n: n != "nights")]
    base = scenario(BASE_FRAME)
    roots = scenario(PROD_FRAME)
    st = Stage(roots, PROD_FRAME)
    tops = landing_tops()
    for part in parts:
        part.stage(st, tops)
    st.finish()
    tool = frozen_dh()
    warehouse = production()
    start_tree = cg.repo_copy(cg.start_repo())
    grading_tree = cg.repo_copy()
    world = ProdWorld(parts, None, None, None, None, None, roots)
    try:
        world.start = run_dh(start_tree, warehouse, base, "deploy", "--component", "seeds", "--component", "releases",
                             tool=tool, run_time="2026-11-01T08:00:00")
        if world.start.code == 0:
            world.release = run_dh(grading_tree, warehouse, base, "deploy", "--component", "seeds", "--component",
                                   "releases", tool=tool, run_time="2026-11-01T09:00:00")
        if world.release and world.release.code == 0:
            world.released = keep(warehouse)
            world.nightly = run_dh(grading_tree, warehouse, roots, "nightly", *PROD_NIGHT_SELECT, tool=tool,
                                   run_time="2026-11-02T23:30:00")
            if world.nightly.code == 0:
                world.night = keep(warehouse)
    finally:
        shutil.rmtree(warehouse.parent, ignore_errors=True)
        shutil.rmtree(tool, ignore_errors=True)
        _drop_copy(start_tree, True)
        _drop_copy(grading_tree, True)
    worlds.append({"parts": list(names), "world": pickle.dumps(world).hex()})
    cache.write_text(json.dumps(worlds))
    os.chmod(cache, 0o600)
    _timed("production_world_sec", started)
    return world


def prod_step(world: ProdWorld, name: str) -> Path:
    """A production warehouse of the world ('released' or 'night'), or the step that failed, as a failure."""
    import pytest
    path = getattr(world, name)
    if path is None:
        for label, step in (("the start tree's release on production", world.start),
                            ("the grading copy's release on production (bin/dh deploy)", world.release),
                            ("the nightly run after the release", world.nightly)):
            if step is None or step.code != 0:
                pytest.fail(f"{label} failed:\n" + (step.output[-4000:] if step else "an earlier step failed"))
    return path
