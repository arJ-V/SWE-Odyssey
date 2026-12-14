# Runbook: the offline store

DuckDB at `$FEATURELY_HOME/offline.duckdb` (ADR 0002). Tables and columns:
[../data-dictionary/offline-store.md](../data-dictionary/offline-store.md).

## Looking at it

```
bin/featctl query "SELECT ref, count(*), max(as_of) FROM meta.runs GROUP BY ref ORDER BY ref"
bin/featctl query "SELECT * FROM snap.customer_sessions_30d__v1 WHERE entity_id = 'c_001234' ORDER BY as_of DESC LIMIT 5"
bin/featctl query --json "SELECT source, count(*) FROM raw.batches GROUP BY source"
```

`featctl query` opens the store read-only through the house connection: session zone UTC, DuckDB's
home under `$FEATURELY_HOME/duckdb`. In Python, `featurely.offline.db.connect(cfg, read_only=True)`
does the same. Opening the file with a bare `duckdb.connect()` gets the process's zone (Chicago on
the batch hosts), so `TIMESTAMP WITH TIME ZONE` arithmetic moves by six hours, and fails outright on
accounts with no home directory.

## The lock

DuckDB lets one process at a time hold the file read-write, and no reader may open it while a writer
holds it. The writers are `offline-nightly` (00:10Z, a few minutes), deploy's `offline` component,
`dataset save`, and erasure. A reader that runs while one of them holds the file fails with:

```
IO Error: Could not set lock on file ".../offline.duckdb": Conflicting lock is held in <program> (PID <pid>)
```

The PID is the holder's. A job: wait for it. A shell, notebook or forgotten `python3 -i` on a batch
host: ask its owner (`ps -o user= -p <pid>`) to close it. Never kill the offline job to free the lock:
its transaction rolls back cleanly, but the night's runs are then late for every reader.

Notebooks open the store read-only (`read_only=True`), on a copy when they need it for more than a
query: `cp $FEATURELY_HOME/offline.duckdb /tmp/mine.duckdb` outside the job window
([postmortem 2025-06-10](../postmortems/2025-06-10-offline-store-locked.md)).

## Runs

- **A night's run is missing.** `bin/featctl materialize --offline` computes every run a version
  lacks in the retention window, and only those. `--ref REF` limits it to one version.
- **A run of a past cutoff is wanted.** It already exists if the cutoff is within
  `runs.retention_days` (60) of today; `materialize --offline --cutoff ISO` computes up to an earlier
  moment, in a sandbox, to see what a run would have been then.
- **A version's definition changed.** Deploy restates (recomputes) every run whose recorded
  `definition_sha` differs from the version's current hash; a published version's change also needs
  an amendment first ([fix-a-published-feature.md](fix-a-published-feature.md)). Restating a version's whole
  window is the slowest thing deploy does; plan it outside the job window.
- **Old runs.** Runs older than the retention window are not computed again but are kept: training sets and saved datasets may pin them (ADR 0010).

A run is the same whenever it is computed: it depends on its cutoff and on the batches that had
landed before it, not on when the job ran. Two runs of the same cutoff that differ mean the
definition differs (`meta.runs.definition_sha`) or the landing area does.

## Ingest

Ingest runs at the start of every offline materialization and takes, per source, the batches that
have landed by the house clock and are not in `raw.batches` yet, in manifest order, in one
transaction per source. `bin/featctl landing ls --source S` against
`SELECT max(landed_at) FROM raw.batches WHERE source = 'S'` shows how far ingest has got.

## Size

The store grows by about one run per batch version per day plus the day's events; `raw.events`
dominates. Check with:

```
bin/featctl query "SELECT database_size, wal_size FROM pragma_database_size()"
```

DuckDB does not always give the space of removed rows back to the file system: after a large
erasure or restatement the file can stay bigger than its contents. That is expected.

## Never

- Write to `raw.*`, `snap.*` or `meta.runs` by hand. Every value a reader sees comes from code that
  can be rerun; a hand edit is a value nobody can reproduce. Erasure is the one exception and has its
  own tool ([erasure.md](erasure.md)).
- Drop a run table of a version that a saved dataset names (`bin/featctl dataset list`).
- Copy a production store into a sandbox by hand: `bin/featctl deploy --all` restores the production
  copy, and the components after it upgrade it to your tree.
