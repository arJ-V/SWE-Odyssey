# Runbook: export troubleshooting

Exports are CSV files that the scheduler writes each night from the marts and raw tables
(`modules/exports/src/main/resources/exports/`, `deploy/schedules.yaml`) for systems we do not run.
When one is wrong, the receiving team notices first and tells the export's owner. Every export has
an `owner:`, and the owner tells us. This runbook says where to look, in order, and what we may
and may not change on the way (ADR 0025).

## First, which kind of wrong

| Symptom | Most often | Look at |
|---|---|---|
| no file | the job did not run, or failed | the scheduler's log for the job; the command's exit |
| a lock error | the export opened the warehouse while another process held it | ADR 0010; who held the file |
| an empty file (header only) | no rows for that date, or the wrong date | the date the job was run for; the mart under it |
| a short file | rows booked on another day; rows filtered out | the mart's header ("Which day a row is on") |
| a header changed | a mart under the export changed a column | `ExportContractsTest`, `ExportFilesTest`; the mart's last change |
| values shifted or wrong | a receiving import by position after a column change; a mart's logic | the contract; the mart's model tests |

## Rules while investigating

- **Reproduce with the same date, from a stopped warehouse.** `cdcctl export NAME --date
  YYYY-MM-DD --out /tmp/NAME.csv` in a working tree with a restored warehouse (`cdcctl warehouse
  restore`, runbook `on-call.md`). Never produce a file on the bridge host by hand. Files for
  receiving systems come from the scheduler only.
- **Run in UTC.** A business date is a UTC day (ADR 0030). Before producing an export or querying a
  mart on a workstation, `export TZ=UTC`. A file made in another zone books the night's rows on
  the wrong day (postmortem `2025-11-export-timezone.md`), and comparing it with the scheduler's
  file finds a difference that is not there.
- **Find the mart, then its inputs.** `cdcctl marts consumers` lists which marts and exports read
  a relation. Read backwards from the export to the raw tables, and compare each step's rows for the
  date with `cdcctl wh query`. Stop at the first step that differs from what the owner expected.
  That is where the fault is.
- **Check the day before the data.** Most "missing rows" are rows booked on another day: the
  invoice's issue time against its due date, a refund's creation against its completion, the day a
  ticket was opened against the day it closed. The add-a-mart table says which column each mart
  books on.
- **A file for a past date reflects today's data.** Exports on current-state marts give today's
  view of an earlier date. A refund that failed since then is gone from that day's file. That is
  how the contract is written, not a fault. If the owner needs the file as it was, the file
  produced on that night is the record, and the receiving system keeps it.

## What may change, and how

- **The mart's logic.** If the mart is wrong, fix the mart in a release, with a model test that
  fails before the fix (runbook `add-a-mart.md`). Re-run the export for the affected dates from
  the scheduler after the release, and tell the owner which dates were re-sent.
- **The header: only with the owner.** A change to the columns an export carries is a change to
  the contract (ADR 0025). The receiving system changes its import first. The release's changelog
  says so.
- **Never patch a file.** We do not edit a CSV by hand, and we do not send a file produced
  outside the scheduler. If the right file cannot be produced, the owner is told that, and why.
- **Never change data to fix a file.** If the rows in `raw` are wrong, that is a data-path fault
  (runbook `parity-drift.md`), fixed in the bridge or by a backfill (runbook `backfills.md`), never
  by an export's query that "corrects" values.

## A lock error

Exports read the warehouse file directly, read-only. DuckDB refuses a second open of a file
another process holds, even a read-only one (ADR 0010, 2025-03 postmortem). A lock error means
something else held the file when the export ran: the bridge, a deploy, `marts build`, or a
person's read-write open. Find which from the scheduler's log and the bridge log's times. Do not
retry in a loop. The 2025-03 outage was a retry loop.

## After

- Tell the owner what was wrong, which dates were affected, and when the corrected files were
  sent.
- If the fault was in a mart or a contract, the fix's change description names the exports that
  read it (`cdcctl marts consumers`).
- If the fault would have been caught by a declared `columns:` (an export that predates it), add
  the declaration in the same release.
