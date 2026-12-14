# ADR-0024: Finance reports and period close

Status: accepted (2025-12)

## Context

Finance built its month end from the GL export and spreadsheets. Totals that did not agree were
found weeks later, and nobody could say which version of a month had been closed.

## Decision

- `ll-finance-reports` makes four daily reports: the trial balance, merchant balances, the
  settlement report and the comparison of the ledger with `gl_journal`. They read ledger entries and
  transactions, never `balances`.
- The trial balance books through the GL mapping (`common/journal.py`, ADR-0014). A posting rule
  with legs and no mapping refuses the report, as it refuses the GL export.
- The settlement report's types are settlement's own list; it does not keep one.
- Report columns are a registry, `contracts/report_columns.yaml`. Payers are withheld from every
  report and file.
- A month is closed in `finance_periods` when every day's trial balance, comparison and settlement
  report pass. Only finance-ops closes and reopens, and a reopen names its reason.

## Consequences

A type added to the posting rules needs its GL mapping before its first day can be reported or
closed. The reports are reproducible from the ledger alone.
