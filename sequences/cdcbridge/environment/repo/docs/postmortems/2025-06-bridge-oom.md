# 2025-06-10: the bridge ran out of memory on one large transaction

**Summary.** A storefront clean-up script rewrote every row of `app.addresses` nine times in one
transaction. The bridge assembles a whole transaction in memory before it applies it, and it ran
with the CLI's 256 MB heap. It failed with `OutOfMemoryError` on that transaction, was restarted
by its supervisor, read the same transaction again, and failed again, fourteen times in 70
minutes. Nothing was lost. The warehouse was 3 hours behind at the worst, and support's morning
address report was late.

**What happened.**

- 09:12 A storefront support engineer ran a postcode clean-up script against the shop. It
  normalised spacing, case and country codes in three passes, each pass over every address with
  three statements, all inside one `BEGIN ... COMMIT`. That made about 80,000 updated rows, each
  carrying the full row in the stream.
- 09:41 The transaction committed. Logical decoding sends a transaction at its commit (2024-09
  postmortem), so the bridge received it all at once.
- 09:43 The bridge failed: `java.lang.OutOfMemoryError: Java heap space` in
  `TransactionAssembler.add`. The supervisor restarted it.
- 09:44 to 10:53 Fourteen restarts. Each one resumed from the confirmed position, before the big
  transaction, read it again and failed at the same point. Meanwhile the shop's later
  transactions queued behind it in the slot.
- 10:20 On call was paged for checkpoint age and found the restart loop in the log. The log's
  last lines changed with each restart, and it took twenty minutes to establish that no batch had
  committed since 09:41.
- 10:55 On call stopped the supervisor and started the bridge in the foreground with
  `JAVA_TOOL_OPTIONS=-Xmx2g`. It applied the transaction in one batch in 4 minutes, then the
  backlog.
- 12:30 The bridge was caught up. It was restarted under the supervisor with the old settings,
  which was safe once the transaction had been confirmed.

**Impact.**

- About 3 hours without new data in the warehouse at the worst point. Support's address report
  for the morning was late. Finance's reports were not affected (the 07:00 runs were done).
- The source's slot retained about 900 MB of WAL. No alarm fired at the source.
- No data was lost or duplicated.

**Why.**

- *A transaction is applied whole.* A batch holds whole transactions, so that the warehouse never
  shows half of one (ADR 0003). `CDC_BATCH_CHANGES` bounds a batch *between* transactions. A
  single transaction larger than the bound is still one batch, and it is held in memory while it
  is assembled. That is a design choice, and we keep it.
- *The bridge had the CLI's heap.* `cdcctl run` started the bridge with the JVM options of the CLI
  itself (`-Xmx256m`), which are sized for a command, not for a stream.
- *The restart loop could not help.* An out-of-memory failure on a transaction repeats on every
  restart until something changes. The supervisor restarted immediately and without limit.
- *The script was not a "bulk fix".* Since 2024-09 the DBAs announce bulk fixes to us. A support
  engineer's clean-up script went through neither the DBAs nor the announcement.

**What went well.**

- The checkpoint-age page caught it.
- A larger heap fixed it with no change to the bridge's code or data.

**Fixes.**

- The bridge's JVM has its own options, separate from the CLI's. `javaCommand` (`Wiring.kt`)
  starts it with `-Xmx512m`. The bridge host's environment may raise it further with
  `JAVA_TOOL_OPTIONS`.
- The supervisor backs off: a restart after 10 s, then 1 min, then 5 min, then it gives up and
  pages. A crash that repeats is a page, not a loop.
- The storefront's bulk-change review now covers scripts run by anyone against the shop, not only
  the DBAs' own fixes.
- Follow-ups that came later: `source health` reports transactions spilled to disk during decoding
  (`S503`) and long open transactions (`S501`), see ADR 0020. The bridge writes a stop report as
  it exits (ADR 0029), so the next loop of this kind shows its cause and the warehouse's position
  in one file. An out-of-memory *kill* by the kernel still leaves no report, by design.
