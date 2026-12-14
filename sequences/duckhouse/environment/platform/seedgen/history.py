"""Production's warehouse for duckhouse (docs/design/duckhouse/HARDENING-V2.md, "The production world").

    python -I -B history.py <base repository> <full drops> <landing> <close root> <out warehouse>

Replays production's schedule over the vendors' files with the base repository's own tool (its `dh`
package and dbt project), so production holds what that code really leaves:

- every night from 2026-06-01 to 2026-10-31, the landing as it stood that night (Siskin's events kept for
  35 days), then `dh nightly --select fct_product_events` (incremental, the base's own branch);
- every Sunday at 03:00, `dh backfill` (the base's backfill over the landing window);
- on 2026-10-24 Siskin replaces one old partition with a shorter copy (the landing's version of it), so
  the backfill of 2026-10-25 is refused by its shrink guard;
- on 2026-10-31, after the night's run, one full `dh nightly` of every model over the whole landing.

The release ledger holds production's earlier steps (0001-0011), pruned from the repository long ago.
Runs in the platform-data image's build with the graders' toolchain; the landing is replayed at the
landing's own path (<landing>), which then holds the final landing again. Nothing here ships.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import os
import shutil
import sys
import tempfile
from pathlib import Path

START, END = dt.date(2026, 6, 1), dt.date(2026, 10, 31)
LANDING_DAYS = 35
REPLACED = (dt.date(2026, 9, 30), dt.date(2026, 10, 24))   # (partition, the day Siskin replaced it)
PROFILE = """\
duckhouse:
  target: prod
  outputs:
    prod:
      type: duckdb
      path: "{warehouse}"
      threads: 4
      settings:
        TimeZone: UTC
"""
# Production's earlier release steps: (number, file name, applied on, phase, content). Applied before or
# during the replay's months and pruned from the tree since; only the ledger remembers them.
EARLIER = [
    (1, "0001_ops_schema.sql", "2026-05-06T10:12:00", "pre", "create schema if not exists ops;\n"),
    (2, "0002_drop_stg_tallybird__invoices_v1.yml", "2026-05-06T10:12:30", "pre",
     "op: drop\nrelation: staging.stg_tallybird__invoices_v1\n"),
    (3, "0003_audit_schema.sql", "2026-05-13T09:40:00", "pre", "create schema if not exists audit;\n"),
    (4, "0004_rename_ticket_events_agent.sql", "2026-05-20T14:05:00", "pre",
     "alter table if exists marts.fct_ticket_events rename column agent to assignee;\n"),
    (5, "0005_drop_mart_sales__pipeline_old.yml", "2026-06-03T11:20:00", "pre",
     "op: drop\nrelation: marts.mart_sales__pipeline_old\n"),
    (6, "0006_rekey_fct_ticket_events.sql", "2026-06-17T16:45:00", "pre",
     "-- Plover's event number became the key (ADR 0007).\n"
     "delete from marts.fct_ticket_events where ticket_event_id is null;\n"),
    (7, "0007_backfill_fct_ticket_events.yml", "2026-06-17T16:46:00", "post",
     "op: backfill\nfact: fct_ticket_events\n"),
    (8, "0008_drop_int_revenue__lines_v1.yml", "2026-07-08T10:02:00", "pre",
     "op: drop\nrelation: intermediate.int_revenue__lines_v1\n"),
    (9, "0009_drop_mart_product__dau_old.yml", "2026-08-12T15:30:00", "pre",
     "op: drop\nrelation: marts.mart_product__dau_old\n"),
    (10, "0010_reference_country_regions.sql", "2026-09-02T09:15:00", "pre",
     "-- Regions moved to the seed; the hand-made table goes.\ndrop table if exists reference.country_regions_manual;\n"),
    (11, "0011_drop_mart_support__csat_weekly.yml", "2026-10-07T13:50:00", "pre",
     "op: drop\nrelation: marts.mart_support__csat_weekly\n"),
]


def say(text: str) -> None:
    print(f"history: {text}", flush=True)


def main() -> int:
    repo_src, full, landing, close_root, out = (Path(p).resolve() for p in sys.argv[1:6])
    work = Path(tempfile.mkdtemp(prefix="dh-history-"))
    final_landing = work / "landing-final"
    shutil.copytree(landing, final_landing)
    shutil.rmtree(landing)
    repo = work / "repo"
    shutil.copytree(repo_src, repo, ignore=shutil.ignore_patterns("warehouse", ".dh", ".lake", ".sandbox", "target"))
    shutil.rmtree(repo / "releases", ignore_errors=True)
    (repo / "releases").mkdir()
    out.parent.mkdir(parents=True, exist_ok=True)
    warehouse = out
    if warehouse.exists():
        warehouse.unlink()
    profiles = work / "profiles"
    profiles.mkdir()
    (profiles / "profiles.yml").write_text(PROFILE.format(warehouse=warehouse))
    os.environ.update(DH_PROJECT=str(repo), DH_PROFILES_DIR=str(profiles), DH_WAREHOUSE=str(warehouse),
                      DH_WORK=str(work / "dh"), DH_DROPS_ROOT=str(landing), DH_CLOSE_ROOT=str(close_root),
                      DH_LAKE_ROOT=str(work / "lake"), DH_PROD_WAREHOUSE=str(work / "none.duckdb"),
                      HOME=str(work), DBT_SEND_ANONYMOUS_USAGE_STATS="false", DO_NOT_TRACK="1", TZ="UTC")
    sys.path.insert(0, str(repo))
    import dh  # noqa: E402  (the base repository's own tool)
    from dh import backfill, build, ledger, release  # noqa: E402
    from dbt.cli.main import dbtRunner  # noqa: E402

    def dbt_in_process(*args: str, quiet: bool = False) -> int:
        argv = [*args, "--project-dir", str(repo), "--profiles-dir", str(profiles), "--target-path",
                str(work / "dh" / "target"), "--log-path", str(work / "dh" / "logs")]
        if "--quiet" not in argv:
            argv.insert(1, "--quiet")
        result = dbtRunner().invoke(argv)
        # dbt-duckdb keeps its DuckDB connection for the process; dh opens the file itself between runs.
        from dbt.adapters.duckdb.connections import DuckDBConnectionManager
        if DuckDBConnectionManager._ENV is not None:
            DuckDBConnectionManager._ENV.close()
            DuckDBConnectionManager._ENV = None
        if not result.success:
            say(f"dbt {' '.join(args)} failed: {result.exception}")
        return 0 if result.success else 1

    for module in (dh, backfill, build, release):
        module.dbt = dbt_in_process
    import dh.deploy  # noqa: E402
    dh.deploy.dbt = dbt_in_process

    def at(when: str) -> None:
        os.environ["DH_RUN_TIME"] = when

    def landing_day(day: dt.date) -> None:
        """The landing on `day`: that day's Siskin files arrive, files older than the window go."""
        rel = Path("siskin") / "events" / f"dt={day.isoformat()}"
        if (full / rel).is_dir():
            shutil.copytree(full / rel, landing / rel)
        gone = day - dt.timedelta(days=LANDING_DAYS)
        shutil.rmtree(landing / "siskin" / "events" / f"dt={gone.isoformat()}", ignore_errors=True)
        if day == REPLACED[1]:
            part = Path("siskin") / "events" / f"dt={REPLACED[0].isoformat()}"
            for path in sorted((final_landing / part).glob("*.parquet")):
                shutil.copyfile(path, landing / part / path.name)
            say(f"{day}: Siskin replaced {part}")

    def record_earlier(until: dt.datetime) -> None:
        for number, name, when, phase, content in EARLIER:
            stamp = dt.datetime.fromisoformat(when)
            if stamp > until or number in ledger.applied():
                continue
            at(when)
            run = ledger.Run("deploy")
            with ledger.connect() as con:
                con.execute("insert into ops.releases values (?, ?, ?, ?, ?, ?)",
                            [number, name, hashlib.sha256(content.encode()).hexdigest(), phase, ledger.run_time(), run.id])
            at((stamp + dt.timedelta(minutes=4)).isoformat())
            run.finish(True, f"applied {name}")

    (landing / "siskin" / "events").mkdir(parents=True)
    backfills: dict[dt.date, tuple[int, str]] = {}
    day = START
    record_earlier(dt.datetime.combine(START, dt.time(0)))
    while day <= END:
        if day.weekday() == 6 and day > START:       # Sunday 03:00: the weekend backfill
            at(f"{day.isoformat()}T03:00:00")
            if day > REPLACED[0]:
                held = backfill.landing_rows("siskin/events", REPLACED[0])
                import duckdb
                con = duckdb.connect(str(warehouse), read_only=True)
                loaded = con.execute("select count(*) from marts.fct_product_events where _source_file like ?",
                                     [f"%dt={REPLACED[0].isoformat()}/%"]).fetchone()[0]
                con.close()
                say(f"{day}: dt={REPLACED[0]} has {held} rows in the landing, {loaded} in the fact")
            backfills[day] = backfill.backfill("fct_product_events")
            say(f"{day} backfill: {backfills[day][1]}")
        landing_day(day)
        record_earlier(dt.datetime.combine(day, dt.time(23, 59)))
        at(f"{day.isoformat()}T23:30:00")
        if day == START:
            assert dbt_in_process("seed") == 0
            code = build.nightly(["--select", "+fct_product_events"])
        else:
            code = build.nightly(["--select", "fct_product_events"])
        assert code == 0, f"the nightly run of {day} failed"
        day += dt.timedelta(days=1)
    # The night of the 31st: the whole landing (every vendor), and one full nightly run of every model.
    shutil.rmtree(landing)
    shutil.copytree(final_landing, landing)
    at(f"{END.isoformat()}T23:50:00")
    assert build.nightly([]) == 0, "the full nightly run of 2026-10-31 failed"
    failed = {d: r for d, r in backfills.items() if r[0] != 0}
    assert list(failed) == [dt.date(2026, 10, 25)], f"expected exactly the backfill of 2026-10-25 to fail: {failed}"
    assert "shrink guard" in failed[dt.date(2026, 10, 25)][1], failed
    import duckdb  # noqa: E402
    con = duckdb.connect(str(warehouse))
    con.execute("checkpoint")
    for name, rows in con.execute("""select schema_name || '.' || table_name, estimated_size from duckdb_tables()
                                     where schema_name in ('marts', 'ops', 'legacy') order by 1""").fetchall():
        say(f"{name}: {rows} rows")
    con.close()
    shutil.rmtree(work, ignore_errors=True)
    say(f"production's warehouse: {warehouse} ({warehouse.stat().st_size // 1024} KiB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
