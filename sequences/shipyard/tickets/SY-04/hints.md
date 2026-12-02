# What a teammate would tell you first

- The rule we wrote down (docs/adr/0004) is a lease with a heartbeat: the lock item has an
  `owner` token and a `lease_until`; it is free when there is no item *or* the lease has run
  out; the holder extends its own lease as it goes. `pipeline/lock.py` only does the first
  half: it acquires when no item exists and deletes the item at the end.
- The table has a TTL attribute (`expires_at`), but TTL deletion is lazy. An expired item can
  stay in the table indefinitely (here it is never removed), and it still makes
  `attribute_not_exists` fail. Expiry has to be decided from `lease_until` against the clock.
- "Free or expired" has to be the condition of the write that takes the lock
  (`attribute_not_exists(service) OR lease_until < :now`). Reading the item first and then
  writing lets two deploys both see it free. Heartbeat and release are conditional on still
  being the owner.
- A deploy must check that it still owns the lock immediately before every call that changes
  something live (code, configuration, a version, the alias), and inside long loops such as
  the canary's. If it does not own it any more it may only undo its work after getting the
  lock back; if someone else holds it, it must leave everything alone.
- The lock table is touched only in `pipeline/lock.py` (gate rule `H4-lock-discipline`). A new
  event type needs a contract file in `contracts/events/` (`H5-records-and-events`). A new
  command is a module in `cli/`; `shipctl lock status|break` can be one module with two
  sub-actions.
- The runner rolls back only stages that completed. A stage interrupted in the middle (the
  canary, when the lock is lost) has left weights on the alias that somebody must remove.
