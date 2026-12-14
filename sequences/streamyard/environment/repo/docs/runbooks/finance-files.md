# Runbook: checking finance's export files

The daily export (ADR 0011) is a file per run under the export directory and a row of
`finance_export_runs` with the file's checksum, its counts and its totals per currency. Finance
takes the latest run of each day. This page is about checking files before and after they are
handed over; re-running a day is finance-re-export.md.

## Which runs exist

```
bin/streamctl finance-status                         # the latest 14 days with runs
bin/streamctl finance-status --from 2026-06-01 --to 2026-06-07 --runs
curl -s 'localhost:8300/v1/finance/exports?from=2026-06-09&to=2026-06-09' | jq .
```

`finance-status` shows per day how many runs it has had, the latest run's id, time and counts, and
whether its file is in the export directory unchanged (`ok`), missing (`not in <dir>`: made on
another host), changed after the run, or never written (the run failed after its row).
`--runs` lists the superseded runs under each day.

## Does a file still say what its run recorded

```
sy-finance-export --check --day 2026-06-09           # the latest run of the day
sy-finance-export --check --from 2026-06-01 --to 2026-06-07
sy-finance-export --check --run 12
```

For each run: the file's checksum, its day, its order and refund counts and each section's totals
per currency against the run's row. Each disagreement is printed as what, wanted (the run) and got
(the file); the exit code is 1 if any run disagrees. The check reads the file and the run's row
only. It does not recompute anything from the tables and does not compare one section of a file
with another: a file that agrees with its run is the file the export wrote, no more.

Run it before a file is sent anywhere by hand, and after copying files between hosts (`--dir`
points it at another directory).

## What changed between two runs

```
sy-finance-export --diff 11,12                       # section by section, keyed by each row's id
sy-finance-export --diff 11,12 --max 0               # every changed row, not the first 20 of each kind
```

Rows only in the old run, only in the new one, and in both with a different value, per section,
with each section's totals before and after. Use it after a re-export: the rows that changed
should be the ones the fix was meant to change, and nothing else.

## Looking at a file

```
sy-finance-export --show 12 --format summary         # sections, row counts, totals
sy-finance-export --show 12 --format jsonl | jq 'select(.section=="refunds")'
curl -s 'localhost:8300/v1/finance/exports/12/file?section=daily&limit=50' | jq .
```

The file's columns are a contract with finance (ADR 0011): code that reads a file reads it by its
header (`finance.ParseFile`), so an added column does not break it; a column whose meaning changes
needs finance's sign-off first.

## When a check fails

- **Changed since the run**: someone edited or overwrote the file. Do not send it; export the day
  again (finance-re-export.md), which makes a new run with its own file.
- **No file recorded**: the export failed after writing its row. Export the day again.
- **A section's total differs from the run's**: the file was edited, or written by different code
  than recorded the run. Keep the file for the post-incident review, and export the day again.
- Tell #finance-data which runs are affected and which run replaces each.
