- Since the read-your-writes change, every GET reads the replica unless its key wrote in the last 2
  seconds; Rails' database selector decides per request with the house's resolver context. ADR 0004's
  rule is that a client always sees its own writes.
- `shiftctl locks` looks at the primary only. The lock policy keeps a release's statements from waiting
  more than 2 seconds there.
- On the replica, the startup process replays a release's ACCESS EXCLUSIVE lock as soon as it arrives.
  It waits behind any replica query holding the table (a staff report reads in one long REPEATABLE READ
  transaction), every new replica read of the table queues behind it, and replay stops meanwhile. The
  platform's settings decide how long (`SHOW max_standby_streaming_delay`, 30 s; `hot_standby_feedback`
  off). `shiftctl hold snapshot orders --replica` and `shiftctl release` reproduce it.
- A replica session's `lock_timeout` covers that wait. Rails retries a statement that timed out on a lock
  once when it is not in a transaction, so a timeout surfaces after about twice its length.
- The writing role (the primary) is always there to answer a read.
- Replay is serial: while it waits for that lock, nothing after it is applied, on any table. A key that
  wrote 3 s ago reads, say, its customer from a replica that does not have the write yet; a fallback that
  only catches lock timeouts never sees it, because the customer table is not locked.
  `pg_current_wal_lsn()` on the primary and `pg_last_wal_replay_lsn()` on the replica say how far replay has got.
- Staff reports do not all read the same way: orders by region opens its own snapshot; the others share
  `Reports::Snapshot` (one REPEATABLE READ read on the replica).
