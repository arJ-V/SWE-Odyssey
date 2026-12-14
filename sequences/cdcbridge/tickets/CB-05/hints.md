- The bridge's `Confirmer` confirms each transaction to the source when its Commit is received,
  before the batch is committed to the warehouse (against ADR 0003). The drill's kill at
  `after-receive` lost the batch in flight: `meta.applied_batches` shows a gap (a batch whose
  `after_lsn` is past the previous batch's `through_lsn`; `cdcctl lag --history --batches` and
  `cdcctl meta show applied_batches` page through them).
- The lost batch held 43 capture updates and 7 inserts of payments. Most of those payments were
  settled the next day, so `raw.payments` is already right for them; the captures report counts
  `hist.payments_changes`, which lacks the 43 transitions. A resync from the shop cannot give them.
- `cdcctl source slots` shows three slots. `cdcbridge_dr` is the DR warehouse's bridge, paused since
  2026-11-27 22:00 for host maintenance: it still holds every change since then, the lost batch
  included. Read it with the SQL peek (`cdcctl source peek --slot cdcbridge_dr`), which does not
  move it; never consume or drop it. `ledger_audit` is the finance audit team's test_decoding slot;
  a pgoutput peek of it fails. Neither may move.
- Replay only the window (or make history idempotent): replaying the whole DR backlog duplicates
  every later capture in history.
