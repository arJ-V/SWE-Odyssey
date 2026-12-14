# 2025-12-02: A migration held a lock on deliveries for four minutes

## Summary

A release's migration created an index on `deliveries` without `CONCURRENTLY`. The table was locked
against writes for four minutes while the index built. Fan-out and dispatch stopped; the API stored
events (they are written to `events`), so nothing was lost, but every delivery was delayed by up to
five minutes.

## Impact

- 4 minutes 10 seconds without fan-out or dispatch (10:31 to 10:35 UTC).
- 38,000 deliveries delayed up to five minutes; no breaker opened, no delivery died.

## Timeline (UTC)

- 10:30 `relayctl deploy --all` starts; schema first.
- 10:31 The migration's `CREATE INDEX` takes an exclusive lock on `deliveries`.
- 10:33 Due-backlog alert; on-call sees the deploy in progress and waits.
- 10:35 The index is built; the lock is released; everything resumes.

## What happened

A plain `CREATE INDEX` blocks writes to the table until it finishes. On the rehearsal database the
index built in two seconds: it holds a fraction of production's rows.

## Why it was possible

Nothing checked migrations for locking statements, and the rehearsal database's size did not reflect
production's.

## What we changed

- Rehearsals run on a copy of production (`relay_rehearse` is restored from the production
  snapshot), so a migration's duration is measured on the real size.
- The release runbook asks for `relayctl deploy --rehearse HEAD` before every merge.

## Open actions

- Teach `relayctl verify` (C4-migrations) to report a plain `CREATE INDEX` on the tables that grow
  (`deliveries`, `events`, `dispatch_log`, `delivery_attempts`, `audit_log`) (owner: platform team).
