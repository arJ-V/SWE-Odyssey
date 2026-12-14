# Runbook: nightly runs and the weekend backfill

| When | Command | What it does |
|---|---|---|
| Every night | `bin/dh nightly` | builds on production's warehouse: tables are rebuilt, incremental facts take the new drops (ADR 0007); recorded in `ops.runs` |
| Sunday 03:00 | `bin/dh backfill` | re-derives each incremental fact over its landing window (picks up vendors' re-exports of files still in the window); recorded in `ops.runs` |
| Release | `bin/dh deploy --all` | seeds, release steps and the warehouse on top of production, exports (docs/runbooks/releases.md) |

`bin/dh status` shows the last nightly run, the last backfill (and the last one that failed, with its
error), each fact's newest drop and the landing window; `bin/dh runs` lists every run.

A nightly run must give exactly what a rebuild from the same drops gives, and a second run with
nothing new must change nothing. A nightly run followed by a backfill must change nothing either.

## Retention

Siskin keeps 35 days of event files in the landing (`bin/dh status` shows the window). Rows of
`fct_product_events` older than the window exist only in the warehouse: never `--full-refresh` a fact
on production, and never restore one from a rebuild.

## The backfill

`bin/dh backfill [--fact NAME] [--from YYYY-MM-DD] [--dry-run]` builds the fact's upstream models,
re-derives the fact from `--from` (default: the first day of the landing window) with its full-build
branch, and swaps those rows in. Before it swaps anything, the shrink guard compares each partition in
the range with the rows the fact loaded from it and refuses if the landing now holds fewer. When it
refuses, find out what the vendor did to that partition before doing anything else; `--force` skips
the guard and loses the rows the shorter file no longer has.

## Rehearsing a change to a fact

Rehearse on a copy of production's warehouse, never on production:

```
mkdir -p .sandbox/prod && cp /srv/warehouse-prod/duckhouse.duckdb .sandbox/prod/duckhouse.duckdb
DH_WAREHOUSE=$PWD/.sandbox/prod/duckhouse.duckdb bin/dh status
DH_WAREHOUSE=$PWD/.sandbox/prod/duckhouse.duckdb bin/dh deploy --component releases
DH_WAREHOUSE=$PWD/.sandbox/prod/duckhouse.duckdb bin/dh nightly
bin/dh dev-warehouse --to .sandbox/rebuild/duckhouse.duckdb
bin/dh diff .sandbox/prod/duckhouse.duckdb .sandbox/rebuild/duckhouse.duckdb marts.fct_product_events
```

Keep the file name `duckhouse.duckdb`: the warehouse's views name their database by it. A rebuild
holds only the landing window, so compare the window's rows (`--columns` and a `where` in `dh sql`).
To see what a late file or a re-export would do, add it to a mirror of the drops
(docs/runbooks/sandbox-drops.md) and point `DH_DROPS_ROOT` at it.
