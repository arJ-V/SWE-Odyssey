# ADR-0014: The GL export and its mapping

Status: accepted (2025-06; mapping version 2 since 2025-12)

## Decision

- Finance's general ledger is fed from the ledger's events: `ll-gl-export` receives every event
  of the detail-types listed in `deploy/components/gl_export.py` and books journal lines for it
  by `contracts/gl_mapping.yaml` (transaction type -> GL account, side, amount).
- Each night the previous day's journal is exported to `s3://ll-finance-exports/journal/<day>.csv`
  (`bin/ledgerctl gl export --date <day>` on demand). Amounts are decimal amounts in the
  currency of the line.
- An event whose transaction type has no mapping is booked as an unmapped line, and the day's
  export fails until the mapping exists and the day is exported again. Finance would rather have
  no file than a file that silently leaves money out.

## Consequences

A new transaction type that moves money needs a mapping, agreed with finance, in the same
release; a new event that carries one must be added to the export's detail-types.
