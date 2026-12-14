# sy-finance-export

Writes finance's daily export (ADR 0011): for a day, a CSV file under the export directory and a
row of `finance_export_runs` with the file's checksum, its counts and its totals per currency.
Finance takes the latest run of each day (docs/integrations/finance.md).

| | |
|---|---|
| Kind | a command, run each morning for the day before, and again for a day whose figures a release changed (docs/runbooks/finance-re-export.md) |
| Reads | `orders`, `refunds`, `store_daily_totals`, the store directory |
| Writes | the file (`SY_EXPORT_DIR`, default `var/exports/`), `<day>/run-<id>.csv`; a row of `finance_export_runs` |
| Code | `cmd/sy-finance-export/` (`main.go` exports, `inspect.go` reads), `internal/finance/` |
| Also as | `bin/streamctl finance export --day D` |

```
sy-finance-export --day 2026-06-09
sy-finance-export --from 2026-06-01 --to 2026-06-07
```

prints one line per day: the run id, the counts, the daily totals and the file's path.

## The file

One CSV file per run: a title record with the day, then three sections, each a `section,<name>`
record, a header record and the rows (`internal/finance/file.go` describes the shape):

| Section | One row per | Selected by |
|---|---|---|
| `orders` | order placed at a store that day and not cancelled | the store-local day (ADR 0004), store by store |
| `refunds` | refund created that day | the UTC day of `created_at`, as payments books refunds |
| `daily` | store with a total for that day | `store_daily_totals.day` |

The columns of each section are its header. Code that reads a file reads it by the header
(`finance.ParseFile`) and needs only each section's id, amount and currency columns
(`finance.SectionSpecs`), so a column added later does not break a reader. Adding a column is
fine; changing what one means needs finance's sign-off (ADR 0011).

A day's window for a store runs from the store's local midnight to the next one, whatever the
day's length (docs/postmortems/2026-04-01-finance-file-dst.md).

## Runs

Every export of a day is a new run; an old run's row and file never change. The run's row is
written before its file, so a run whose file could not be written has a row and no file
(`finance-status` and `--check` report it). `GET /v1/finance/exports` lists runs;
`GET /v1/finance/exports/{run}` says whether a run is the day's latest and whether its file still
agrees with it.

## Checking and comparing

`--check`, `--show` and `--diff` read runs and files and write nothing (inspect.go):
docs/runbooks/finance-files.md. `bin/streamctl finance-status` shows the runs per day and the
state of each latest file.

## Operating it

- It logs a warning at start that it has no entry in `deploy/services.yaml`: it is a command, not
  a service (ADR 0017).
- Re-exporting a day: docs/runbooks/finance-re-export.md.
