# Runbook: the nightly CSV export

`bin/featctl export-csv --date YYYY-MM-DD` (job `csv-export`, 00:40Z, after `online-daily`) writes
`$FEATURELY_HOME/exports/customer_features_<YYYYMMDD>.csv`: one row per account with values in
`customer_core` or `customer_refunds`, the columns of `legacy/csv_export/columns.yaml`. The jobs that
read it run after it (`deploy/schedule.yaml`). To be retired (ADR 0008).

## Rerunning a night

Rerun the export, then every job that reads it, for the same day:

```
bin/featctl export-csv --date 2026-03-02
```

The export reads the online store as it is when it runs: rerun it after the online store has the
night's runs.

## When a reader fails

`no export for <day>` from a reader means the export has not run for that day (or wrote to another
`FEATURELY_HOME`).
