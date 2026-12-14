# ADR 0008: Retiring the nightly CSV export

Status: accepted (2026-01), not done

## Context

`featctl export-csv` (job `csv-export`, 00:40Z) writes
`$FEATURELY_HOME/exports/customer_features_<YYYYMMDD>.csv`, the customer features as the online
store serves them, one row per account, in the form the churn model takes. It was written for
Analytics' notebooks, which moved to the warehouse last quarter. It is the last place in the store
that reads unfilled values and fills them outside the SDK (ADR 0004).

## Decision

The export goes once nothing reads it: whatever still reads it reads its features through the SDK
like every other consumer, and the `export-csv` command, its job and its runbook are removed
together. Nothing that reads it may change what it produces when it switches: `models/churn_v4.json`
takes the export's columns as its inputs (`legacy/csv_export/columns.yaml`).

## Consequences

- Until then, the export runs every night before the jobs that read it (`deploy/schedule.yaml`).
