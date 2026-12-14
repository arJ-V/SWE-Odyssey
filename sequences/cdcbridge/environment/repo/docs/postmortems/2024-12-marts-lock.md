# 2024-12-03: the nightly marts build held the warehouse for an hour

**Summary.** The 02:30 `marts-refresh` job rebuilt the marts as tables in one warehouse
transaction. It held the warehouse file for 64 minutes. The bridge was stopped for the whole
build, the 03:00 data-quality run failed on the lock, and the bridge started 1.3 GB of WAL behind.
No data was lost. Finance's 07:00 reports were on time but ran against a warehouse that had caught
up only at 05:40.

**What happened.**

- 02:30 The scheduler ran `marts-refresh`. At the time the job was `cdcctl stop`, then `cdcctl
  marts build`, then `cdcctl run`. The build created each mart with `CREATE TABLE marts.<name> AS
  SELECT ...`, dropping the old table first, all in one transaction.
- 02:31 to 02:33 The first eight marts were built in under a minute in total.
- 02:33 `ar_aging` started. Its query computed each open invoice's payments with a correlated
  subquery over `raw.payments`. On the night's invoice count, that was about 9,000 invoices times a
  scan of every payment, which DuckDB 0.9 executed as a nested loop.
- 03:00 `dq-nightly` failed: "could not set lock on file". The job had no retry, and the failure
  was reported by mail at 03:01.
- 03:34 `ar_aging` finished. The build committed and the job ran `cdcctl run`.
- 03:34 to 05:40 The bridge applied the night's backlog in bounded batches.
- 06:10 The on-call engineer re-ran `dq-nightly` by hand, and it passed.

**Impact.**

- The bridge was stopped for 64 minutes. At the source, the bridge's slot retained 1.3 GB of WAL
  at the peak. The DBAs' disk alarm did not fire (threshold 5 GB).
- The data-quality run was two hours late.
- Nothing was lost or duplicated, because the bridge resumed from its committed position.
  Parity on invoices and payments the next morning was clean.
- Nobody outside the team saw a wrong number. The morning's reports were complete by 07:00, but
  with an hour less margin than usual.

**Why.**

- *Materialising was a guess.* The marts became tables in 2024-03 because "views over `hist` will be
  slow". Nobody measured it. When we measured after this incident, every mart but `ar_aging`
  answered from the current tables in under two seconds as a view.
- *One transaction for everything.* Building all marts in one transaction made the build atomic.
  It also made its duration the sum of all marts, while holding the writer's lock the whole time.
- *The slow query grew with the business.* `ar_aging`'s correlated subquery was fine at 2,000
  invoices and quadratic in practice. Its build time had doubled every quarter, and the job's log
  showed it, but nobody read the job's log while it passed.
- *The job stopped the bridge.* Stopping the stream so that a report could be rebuilt put the
  reports ahead of the data they report on.

**What went well.**

- Confirm-after-commit (ADR 0003) did what it is for: a long stop cost time, not data.
- The `dq-nightly` failure mail was the first signal, and it named the lock.

**Fixes.**

- Marts are views (ADR 0024). `marts build` replaces views in one short transaction and no longer
  stops the bridge. The marts are as fresh as the tables under them.
- `ar_aging` was rewritten with a join and a grouped subquery, and it answers in about a second.
- A slow mart is fixed in its SQL, never by materialising it again (ADR 0024, rule 6). `cdcctl wh
  explain --analyze` (ADR 0022) now shows the dominating operator without a notebook.
- Jobs that need the warehouse file and fail on its lock report the holder (runbook
  `export-troubleshooting.md`, "A lock error"). The 2025-03 postmortem took this further: one writer,
  and reads through the bridge's socket.
- The marts' model tests (`MartFixture`) run each mart on a scratch warehouse in the build, so a
  mart that does not plan or answer fails before release, not at 02:30.
