# cdcbridge

**Postgres-to-DuckDB change-data-capture bridge.** A Kotlin bridge reads Postgres logical replication (the database's own change stream) and applies it to `raw` tables plus `hist` change logs. A policy file sets each table's key, delete rule and column masking. Production holds the shop database, its replication slots, the warehouse's history and ledgers, and the shop's own views. What carries over: repairs ship as ledger steps through the applier, the source changes only via DBA functions, and where history lives.

The environment runs in Docker; its services run under Docker Compose. The team's command-line tool is `cdcctl`.

| Ticket | Title | What it asks |
|---|---|---|
| CB-01 | Invoice amounts are a cent off | Make amounts exact for new changes and for every row already stored. |
| CB-02 | Replicate orders and order lines | Replicate orders and lines without the shop noticing; a daily order book of non-cancelled orders. |
| CB-03 | Deletes, soft or hard per table | Deletes reach the warehouse, per-table policy, including past deletions; replays idempotent. |
| CB-04 | Customers in the warehouse, masked | Add customers with personal data masked; hashes must join to support tickets. |
| CB-05 | Payments lost in the failover drill | Restore the drill's lost changes; never lose a change on a crash; add `replay-window`. |
| CB-06 | The shop's schema change reaches the warehouse | New source columns arrive automatically, masked by default; backfill what the shop already changed. |
| CB-07 | Retire the nightly dump | Remove the dump; the catalogue stays current and past days unchanged. |
| CB-08 | Contract terms went blank | Restore every contract's last terms, except legal's redactions; survive out-of-order changes. |

Tickets run in this order. Each starts from the environment with the reference changes of the
earlier tickets applied and deployed. `tickets/<ID>/ticket.md` is all the agent is given; the
grader in `tickets/<ID>/tests/` runs against the live environment and is never shown to it.
