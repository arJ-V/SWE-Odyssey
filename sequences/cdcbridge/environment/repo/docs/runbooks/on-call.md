# Runbook: on call

- **Bridge down.** `cdcctl status`, `.cdc/bridge.log`; `cdcctl run`.
- **"source restored since this warehouse was attached".** The source was restored from a snapshot
  after this warehouse was attached (a slot never moves backwards, so a slot behind the
  warehouse's confirmed record means the source went back). The bridge refuses to start. Run
  `cdcctl warehouse restore` (a fresh copy of production's warehouse, which matches the restored
  source), then `cdcctl deploy --all`.
- **Dev cluster.** Your dev `db` is a restore of production; `odyssey-reset` restores it again
  (every slot, its WAL and the pending changes as production has them). Then
  `cdcctl warehouse restore` and `cdcctl deploy --all`.
- **A report is wrong.** Find the mart (`modules/marts`), check its inputs with `cdcctl wh query`
  and `cdcctl wh history <table> <key>`, compare with the source (`psql`).
