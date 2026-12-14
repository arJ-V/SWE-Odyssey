# ADR 0025: Exports are contracts with the systems that import them

Status: accepted (2026-10)

## Context

An export (`modules/exports/src/main/resources/exports/<name>.yaml`) is a query and a business
date that the scheduler turns into a CSV file each night (`deploy/schedules.yaml`). The file goes
to a system we do not run: finance's ledger import, legal's archive, the helpdesk's SLA board, the
catalogue feed. Those systems read the header line and import by column position or name. When a
column moves, they rarely fail loudly. They import the wrong numbers.

Three of our incidents came from exports without anyone touching the export itself:

- a mart under an export renamed a column, and the export's `SELECT *` passed the new name through
  to an importer that matched by name and dropped the column;
- a mart gained a column in the middle, and an importer that read by position shifted every value
  after it by one;
- an export booked rows on the wrong day for two weeks, because the date it was run for and the
  day its rows were booked on followed different clocks (postmortem `2025-11-export-timezone.md`).

The base `Exports.validate` checks only that each query plans.

## Decision

1. **A new export declares its header.** `columns:` lists the columns the file carries, in order.
   `ExportContracts.kt` runs the query with no rows (`LIMIT 0`) and compares the result's labels
   with the declaration. A mart change that renames, drops or reorders a column the export
   carries fails `ExportContractsTest` before the change can merge. The four exports written before
   `columns:` existed have their headers pinned in `ExportFilesTest` instead.
2. **Every export has an owner.** `owner:` is one of the catalog's teams. The owner answers for the
   receiving system, agrees to any change to the header, and is told when an export fails. An
   export without an owner fails the contract check.
3. **No export reads `meta`.** As for marts (ADR 0024): an export reports the business, not the
   bridge.
4. **The business date is a date, not a moment.** `:date` is bound as a `DATE` literal
   (`Exports.kt`). An export selects rows by comparing a date column, or a timestamp cast to a
   date, with it. The day a timestamp falls on is the UTC day (ADR 0030). An export never reads
   the clock: `current_date`, `now()` and `today()` are not used in export queries, so the file
   for a date is the same whenever it is produced.
5. **Say what a date selects.** The definition's comment says which rows a date selects (the day,
   the month to date, the quarter, the next ninety days) and what a run for an earlier date gives.
   Exports on as-of marts age from the data, not from `:date` (runbook `add-a-mart.md`).
6. **The file format is fixed.** Comma-separated, a header line, double quotes only around values
   that need them, NULL as an empty field, numbers as DuckDB prints them (DECIMAL keeps its scale).
   Changing the format is a change of every contract and needs every owner.

## Consequences

- `cdcctl marts consumers RELATION` lists the exports that read a relation, directly or through
  marts, beside the marts and dq rules (ADR 0024). Before a change to a mart, its author asks the
  owners of the exports listed.
- An export's header can change only in a release whose changelog says so and whose description
  names the owner who agreed. The receiving system changes its import first.
- Runbook `export-troubleshooting.md` covers a file that is late, empty, short or wrong.
- `columns:` remains optional for compatibility. Every export written after this ADR declares it.
