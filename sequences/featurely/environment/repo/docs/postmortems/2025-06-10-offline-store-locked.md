# Postmortem 2025-06-10: the offline job could not open the store

Status: closed. Severity: 3 (a morning's scores late, no wrong values). Author: feature-store on-call.

## What happened

An analyst investigating session counts opened `offline.duckdb` on batch host 2 from a notebook on
the evening of 9 June, read-write (DuckDB's default), and left the kernel running overnight. At
00:10Z `offline-nightly` failed at its first statement:

```
IO Error: Could not set lock on file "/var/lib/featurely/offline.duckdb": Conflicting lock is held in /opt/featurely-venv/bin/python3 (PID 41877)
```

The scheduler skipped every job that waits for it: `online-daily`, `csv-export`, and the churn
scorer behind the export. The online store kept serving the run of 9 June, which ADR 0002's serving
rule allows (it is in force until its ttl), so no reader saw a missing value. Growth's morning
report found no churn scores for the 10th at 08:00Z and asked.

## Timeline (UTC)

- 06-09 22:40 notebook opens the store read-write.
- 06-10 00:10 `offline-nightly` fails with the lock error; dependants skipped.
- 06-10 08:00 Growth: no churn scores for today.
- 06-10 08:25 on-call finds the PID, its owner closes the notebook.
- 06-10 08:31-08:52 on-call reruns `materialize --offline`, `materialize --online`, `export-csv` and
  the churn scorer for 2025-06-10. Scores land at 08:52.

## Why it took eight hours

- The job's failure went to the platform queue, which nobody reads at night; nothing paged.
- The lock error named the PID but not the user, and the batch host had four people's notebooks on it.

## What we changed

- Notebooks open the store with `featurely.offline.db.connect(cfg, read_only=True)`, which also sets
  the session zone and DuckDB's home; the analysts' notebook template does this, and the on-call
  runbook has the lock error's row.
- Nobody opens the store read-write on a batch host but the jobs and deploy. Long analyses
  run on a copy of the file.
- The platform team added `featctl query`, a read-only query through the house connection, for the
  one-off questions that used to be a notebook (runbooks/offline-store.md).
- `offline-nightly` failing now pages: everything after it in the night depends on it.

## What went well

The runs computed at 08:31 are the runs an on-time job would have computed: a run depends on its
cutoff and on what had landed before it, not on when it is computed (ADR 0002). Nothing had to be
corrected afterwards, only delivered late.
