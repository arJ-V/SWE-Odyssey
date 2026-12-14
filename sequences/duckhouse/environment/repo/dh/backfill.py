"""`dh backfill`: re-derive an incremental fact over the landing window (docs/runbooks/nightly-runs.md).

Vendors keep a limited window of files in the landing (Siskin: 35 days, ADR 0007), so a fact's rows
older than the window can never be re-derived. The weekend backfill therefore re-derives only the window:

1. builds the fact's upstream models (`+<fact>`, the fact excluded);
2. compiles the fact's full-build branch (the model as a rebuild runs it: one row per grain key);
3. checks the window's files against what the fact loaded from them: the shrink guard refuses when a
   partition of the landing holds fewer rows than the fact holds from it (a vendor replaced a file
   with a shorter one, and splicing would lose rows the fact already has);
4. in one transaction, deletes the fact's rows with an event time from the start of the window on and
   inserts the re-derived ones.

The fact's YAML says where its files land and which column is its event time:
`config.meta.landing` (`<vendor>/<feed>`) and `config.meta.event_time`.

    dh backfill [--fact NAME] [--from YYYY-MM-DD] [--dry-run] [--force]

--from starts later than the window's first day (never earlier: older files are gone). --force skips the
shrink guard.
"""

from __future__ import annotations

import datetime as dt
import json
import re

import duckdb

from . import dbt, drops_root, ledger, warehouse, work

PARTITION = re.compile(r"dt=(\d{4}-\d{2}-\d{2})")


class Problem(Exception):
    pass


def _node(fact: str) -> dict:
    manifest = json.loads((work() / "target" / "manifest.json").read_text())
    for node in manifest["nodes"].values():
        if node.get("resource_type") == "model" and node.get("name") == fact:
            return node
    raise Problem(f"no model {fact}")


def _compiled(node: dict) -> str:
    path = work() / "target" / "compiled" / node["package_name"] / node["original_file_path"]
    return path.read_text()


def landing_window(feed: str) -> list[dt.date]:
    """The days of the feed's partitions in the landing, oldest first."""
    folder = drops_root() / feed
    days = []
    for path in folder.glob("dt=*"):
        match = PARTITION.fullmatch(path.name)
        if match and path.is_dir():
            days.append(dt.date.fromisoformat(match.group(1)))
    return sorted(days)


def _reader(files: str) -> str:
    if files.endswith(".parquet"):
        return f"read_parquet('{files}')"
    if files.endswith(".jsonl"):
        return f"read_ndjson_objects('{files}')"
    return f"read_csv('{files}', all_varchar=true)"


def landing_rows(feed: str, day: dt.date) -> int:
    folder = drops_root() / feed / f"dt={day.isoformat()}"
    exts = sorted({p.suffix for p in folder.iterdir() if p.is_file()})
    total = 0
    con = duckdb.connect()
    try:
        for ext in exts:
            total += con.execute(f"select count(*) from {_reader(str(folder / ('*' + ext)))}").fetchone()[0]
    finally:
        con.close()
    return total


def backfill(fact: str = "fct_product_events", start: str | None = None, dry_run: bool = False,
             force: bool = False) -> tuple[int, str]:
    """Returns (exit code, what happened in one line). Records the run in ops.runs unless dry_run."""
    run = None if dry_run else ledger.Run("backfill")
    try:
        detail = _backfill(fact, start, dry_run, force)
        if run:
            run.finish(True, detail)
        return 0, detail
    except Problem as exc:
        detail = f"backfill failed: {exc}"
        if run:
            run.finish(False, detail)
        return 1, detail


def _backfill(fact: str, start: str | None, dry_run: bool, force: bool) -> str:
    if dbt("run", "--select", f"+{fact}", "--exclude", fact, "--quiet", quiet=True) != 0:
        raise Problem(f"the models upstream of {fact} do not build")
    if dbt("compile", "--select", fact, "--full-refresh", "--quiet", quiet=True) != 0:
        raise Problem(f"{fact} does not compile")
    node = _node(fact)
    meta = (node.get("config") or {}).get("meta") or node.get("meta") or {}
    feed, time_col = meta.get("landing"), meta.get("event_time")
    if not feed or not time_col:
        raise Problem(f"{fact} declares no meta.landing and meta.event_time")
    if (node.get("config") or {}).get("materialized") != "incremental":
        raise Problem(f"{fact} is not incremental")
    days = landing_window(feed)
    if not days:
        raise Problem(f"no files of {feed} in the landing")
    first = days[0]
    begin = dt.date.fromisoformat(start) if start else first
    if begin < first:
        raise Problem(f"--from {begin} is before the landing window ({feed} from {first}): those files are gone")
    relation = node["relation_name"]
    sql = _compiled(node)
    con = duckdb.connect(str(warehouse()))
    con.execute("set TimeZone = 'UTC'")
    try:
        columns = [r[0] for r in con.execute(f"select * from {relation} limit 0").description]
        con.execute(f"create temp table rederived as select * from (\n{sql}\n) where {time_col} >= timestamp '{begin}'")
        checked = [d for d in days if d >= begin]
        loaded = dict(con.execute(
            f"select regexp_extract(_source_file, 'dt=(\\d{{4}}-\\d{{2}}-\\d{{2}})', 1), count(*) from {relation} "
            f"group by 1").fetchall())
        short = []
        for day in checked:
            have, held = landing_rows(feed, day), loaded.get(day.isoformat(), 0)
            if have < held:
                short.append(f"{feed} dt={day} has {have:,} rows in the landing, {held:,} when loaded")
        if short and not force:
            raise Problem("; ".join(short) + " (shrink guard)")
        old = con.execute(f"select count(*) from {relation} where {time_col} >= timestamp '{begin}'").fetchone()[0]
        new = con.execute("select count(*) from rederived").fetchone()[0]
        what = f"{fact} from {begin}: {old:,} rows replaced by {new:,} ({feed}, {len(checked)} day(s) of files)"
        if short:
            what += "; shrink guard skipped (--force)"
        if dry_run:
            return "dry run: " + what
        cols = ", ".join(f'"{c}"' for c in columns)
        con.execute("begin")
        try:
            con.execute(f"delete from {relation} where {time_col} >= timestamp '{begin}'")
            con.execute(f"insert into {relation} ({cols}) select {cols} from rederived")
            con.execute("commit")
        except duckdb.Error as exc:
            con.execute("rollback")
            raise Problem(str(exc).splitlines()[0]) from exc
        return what
    finally:
        con.close()


def run(fact: str, start: str | None, dry_run: bool, force: bool) -> int:
    code, detail = backfill(fact, start, dry_run, force)
    print(f"dh backfill: {detail}")
    return code
