# Runbook: backfills and re-reads

A backfill re-reads rows from the source into the warehouse: after a policy change that keeps a
column it did not keep before, after a codec fix, or after rows were found wrong. In this house a
backfill is always a **resync**. It reads a consistent snapshot of the source table (filtered or
whole), stamps every row with the snapshot's position, and hands the rows to the applier, which
merges them under the LSN guard and records them in history as `r` (ADR 0002, 0008, 0009).

These are the rules. Each says what must be true, not which keys to press. The commands are in
`release.md` and `rehearsal.md`.

## Where a backfill runs

- **In production, a backfill is a warehouse ops step.** It is a numbered file in
  `warehouse/ops/` of a registered kind (`resync`, with `tables` and an optional `where`), reviewed
  with the change that needs it and applied by `cdcctl deploy` (ADR 0008). Never type `cdcctl
  resync` on the bridge host. The ad hoc command exists for working trees and rehearsals, where
  its result is thrown away (postmortem `2026-02-resync-wrong-database.md`).
- **Never write `raw` or `hist` with SQL.** Not from `wh query`, a notebook or a migration. The
  gate refuses it in code and ops steps (`G1-apply-path`, `G4-migrations`). A hand-written
  `UPDATE` would also skip history and the LSN guard, and its rows could then be overwritten by
  an older change.
- **The number is the next free one.** `cdcctl ops diff` prints it for each ledger. A step
  numbered at or below the highest applied is refused at deploy, in production as anywhere.
- **One step, one purpose.** A step that resyncs two unrelated tables for two reasons is two
  steps. The step's file says why in a comment, and the comment names the change it belongs to.

## Scope

- **Read no more than the purpose needs.** `where` is SQL on the *source* table, in the source's
  column names. It is evaluated inside the snapshot, so it selects rows as of the snapshot. Prefer
  a condition on the key or on an indexed column, which the source can plan cheaply.
- **Say what is not re-read.** If the `where` leaves rows out on purpose, the step's comment says
  which and why. The reviewer reads the condition as a claim about the data.
- **A re-read changes values, not decisions.** The rows go through the policy in force at deploy:
  hashed columns are hashed with the current key and settings (ADR 0005), and redacted columns stay
  NULL. A backfill that is meant to change what is kept needs the `tables.yaml` change in the same
  release, ahead of it.
- **History grows.** Every re-read row adds one `r` row to `hist.<table>_changes` (ADR 0009).
  Re-reading a large table twice "to be sure" doubles that table's history for nothing.

## Size and timing

- **Rehearse it and time it.** `cdcctl rehearse new x`, then `cdcctl --rehearsal x deploy --all`
  runs the step against the clone. The deploy log gives the time. A rehearsal clone is a copy of
  production's shop, so the time carries over to within the cluster's load.
- **Large tables read in chunks when rehearsing.** `cdcctl --rehearsal x resync --table T
  --chunk-rows N` reads in key ranges inside one snapshot, with a progress line (ADR 0023). It
  reads the same rows as the whole read. Use it to measure and to watch. The ops kind reads whole.
- **A snapshot is one long transaction at the source.** For as long as it runs, it holds back the
  source's vacuum horizon (ADR 0023). A read that takes more than ten minutes in rehearsal is
  announced to the storefront DBAs and scheduled outside the shop's busy hours, as their bulk
  fixes are announced to us (2024-09 postmortem).
- **The bridge is stopped while deploy runs** (ADR 0010), so the stream waits for the backfill.
  The slot retains WAL meanwhile (runbook `slot-hygiene.md`). Before a long backfill, check that the
  source has room for the WAL of that time.

## Before and after

- **Before:** `cdcctl source health` has no `S2xx` error. `S203` ("the bridge's slot is in another
  database") means the shell points at another database than the bridge reads, and a backfill run
  from it would read the wrong one. `cdcctl status` names the production the warehouse follows.
- **After:** `cdcctl verify-parity --table T` for each table the step read (runbook
  `parity-drift.md`), then `cdcctl status`. A parity difference after a backfill is a finding,
  not noise: the backfill's own rows must match the source they were read from.
- **In the description:** the step's row count from the deploy log, the parity result, and for a
  backfill that changes a column consumers read, the consumers (`cdcctl marts consumers`) and
  their owners.

## What a backfill is not

- It is not a migration. Schema changes are migrations (ADR 0008). A step that needs a column
  that does not exist yet comes after the migration that adds it, in the same release.
- It is not a fix on its own. If rows are wrong because a code path is wrong, the code is fixed
  in the same release, and the backfill comes after the fix in deploy order. Otherwise the next
  change re-breaks the row.
