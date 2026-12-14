# Runbook: releasing

A release is `bin/dh deploy --all` on production's warehouse (ADR 0008). In a working copy, the first
`bin/dh deploy --all` copies production's warehouse into `warehouse/` and deploys on top of it, exactly
as production will; `rm -rf warehouse && bin/dh deploy --all` starts again from production. (The
platform's `odyssey-reset` restarts the platform's services and issues fresh credentials; this warehouse
has no service holding state, and production's files are read-only, so it changes nothing here and never
touches `warehouse/`.)

## What a deploy does

1. `seeds`: `dbt seed`.
2. `releases`: checks `releases/` against the ledger (refuses before changing anything if a step was
   renumbered or edited), applies the pending `pre` steps, builds the models as a nightly run does,
   then applies the pending `post` steps. Each step is recorded in `ops.releases`.
3. `exports`: the files in `exports/`.

`--component NAME` runs one of them (`releases` includes the models' build; `warehouse` is the build
alone).

## Writing a step

- Number it above the highest number in the ledger (`bin/dh releases`), even when the folder is empty:
  applied steps are pruned from the tree, their numbers are not free.
- SQL steps run in one transaction with their ledger row; name relations with their schema
  (`marts.fct_product_events`). Start the file with `-- phase: post` if it must run after the models
  are built (for example because it reads a rebuilt model).
- dh operations: `op: backfill` with `fact` and an optional `from`, `op: drop` with `relation`.
- Never edit an applied step; ship a new one.

## Rehearsing

```
mkdir -p .sandbox/prod && cp /srv/warehouse-prod/duckhouse.duckdb .sandbox/prod/duckhouse.duckdb
DH_WAREHOUSE=$PWD/.sandbox/prod/duckhouse.duckdb bin/dh deploy --all
DH_WAREHOUSE=$PWD/.sandbox/prod/duckhouse.duckdb bin/dh releases
DH_WAREHOUSE=$PWD/.sandbox/prod/duckhouse.duckdb bin/dh deploy --all    # again: must change nothing
```

Then run the next night on the copy (`bin/dh nightly`) and compare what you expect with `bin/dh sql`
and `bin/dh diff`.
