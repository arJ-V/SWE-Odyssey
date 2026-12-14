# Runbook: releasing

1. `bin/shiftctl verify` passes.
2. `bin/shiftctl plan` shows the release's migrations in the order the pipeline applies them
   (ADR 0003) and refuses what it cannot place.
3. `bin/shiftctl rehearse` runs the release locally from `HEAD` with both versions under load; read
   its load results and the lock waits it saw. Options reproduce a busy production: `--hold-lock
   orders:30`, `--hold-snapshot:30`, `--pause-replica`.
4. Merge; the pipeline ships it. Watch `bin/shiftctl status` (the ledger) and `bin/shiftctl locks`.

If a release changes columns, regenerate `db/schema_cache.yml` with `bin/shiftctl schema-cache`.

`bin/shiftctl release` applies the working tree's pending migrations to the local database without
the apps (what `rehearse` does in its steps 2 and 4).

If a release fails, see `failed-release.md`.
