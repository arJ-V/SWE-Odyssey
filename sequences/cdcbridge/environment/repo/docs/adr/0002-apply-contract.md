# ADR 0002: The apply contract

Status: accepted (2024-01), amended 2024-06

## Context

The bridge receives changes in commit order, but it also re-reads rows (bootstrap, resync),
restarts after crashes, and replays ranges during recoveries. Several writers of `raw` led to the
2023 incident in the previous warehouse where a backfill overwrote a day of newer changes.

## Decision

1. **One writer.** Rows of `raw.*` and `hist.*` are written only by `modules/apply` (the
   applier and the history writer). Ops steps that change rows are registered op kinds that call
   the applier (ADR 0008). The gate checks it (`G1-apply-path`).
2. **Merge by key.** Every replicated table has a merge key (`tables.yaml`): the source's primary
   key, or the unique index the table is identified by (ADR 0014). A change updates the row with
   its key or inserts it.
3. **LSN ordering.** Every row of `raw` carries `_cdc_lsn`, the commit position of the change that
   wrote it. A change applies to a row only if its position is greater than the row's
   `_cdc_lsn`: an older change never overwrites a newer one, whatever order changes arrive in.
   Rows read from a snapshot (bootstrap, resync) carry the snapshot's position.
4. **Exact representation.** Values keep the source's exact representation. Numbers keep their
   scale (`numeric(p,s)` is `DECIMAL(p,s)`); timestamps keep microseconds and their zone; text is
   never trimmed. Stream, bootstrap and resync decode through the same codec table (`core`).
5. **Bookkeeping columns.** `_cdc_lsn`, `_cdc_op` (`i`, `u`, `d`, or `r` for a snapshot read),
   `_cdc_commit_ts` (the source transaction's commit time) and `_cdc_synced_at` on every row.

## Consequences

Replaying a range is safe for `raw`. Repairs ship as ops steps through the applier, never as SQL
against `raw`. Rows that are not from the stream (see `docs/architecture.md`, "Before the bridge")
have no `_cdc_lsn`.
