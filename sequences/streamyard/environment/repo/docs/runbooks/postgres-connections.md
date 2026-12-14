# Runbook: database connections, slow queries and locks

Every process has its own small pool (ADR 0017, 0020), named in `pg_stat_activity` by its
service (`application_name`). Background: docs/postmortems/2026-07-08-api-pool-exhausted.md and
docs/postmortems/2026-01-22-postgres-failover.md.

## Symptoms

- The read API answers 503 (`/healthz` or `/readyz` failing) or slowly; `/v1/status` shows the
  pool's `acquired` at its `max` and `empty_acquires` climbing (requests that had to wait for a
  connection).
- A sink's log shows `handler failed; retrying` with errors such as `timeout: context deadline
  exceeded`, `too many clients already` (SQLSTATE `53300`), `canceling statement due to lock
  timeout` (`55P03`) or `deadlock detected` (`40P01`).
- A tool or a deploy hangs on its first query.

## Who holds the connections

```
psql -c "SELECT application_name, state, count(*), max(now() - state_change) AS longest
         FROM pg_stat_activity WHERE datname = current_database()
         GROUP BY 1, 2 ORDER BY 3 DESC"
```

Each of our processes appears under its service name (`sy-api`, `sy-orders`, ...); a tool, which
has no service, appears under the path it was started as (`.../build/streamctl`). A sandbox's processes are in their own database
(`sy_sbx_N`): run the query there too, or drop `WHERE datname = ...` to see every database on the
server.

Then the slow ones:

```
psql -c "SELECT pid, application_name, now() - query_start AS running, wait_event_type, left(query, 120)
         FROM pg_stat_activity WHERE state <> 'idle' ORDER BY query_start LIMIT 20"
```

## Who holds a lock

```
psql -c "SELECT blocked.pid, blocked.application_name, blocking.pid AS blocking_pid,
                blocking.application_name AS blocking_app, left(blocking.query, 120)
         FROM pg_stat_activity blocked
         JOIN pg_stat_activity blocking ON blocking.pid = ANY (pg_blocking_pids(blocked.pid))"
```

An advisory lock taken through `pkg/pg` (ADR 0021) is found by name with `pg.Holder`, which reads
`pg_locks` for the name's key (`pg.LockKey`) and returns the holder's pid, application and since
when.

## What to do

1. **One client's queries fill the read API's pool**: find the route in the proxy's log, and ask
   its owner to slow down or narrow the range. Every request already has a 30 second deadline that
   covers waiting for a connection; nothing is gained by restarting sy-api, which drops every
   request in flight. Long ranges on the older list resources are the usual cause; the newer ones
   cap their windows and page (docs/api.md).
2. **A sink retries on timeouts or locks**: find what blocks it (above). A ledger step or a tool
   holding a long transaction is waited out or stopped by its owner; a sink's own transactions
   are short (ADR 0020, point 3). The runner retries; nothing is lost while it does.
3. **Too many connections on the server**: count by `application_name`. Stray processes (a second
   `up` of a service, a process started by hand, a sandbox's processes left running) show as
   extra rows of a service: `bin/streamctl doctor --only processes` lists what `up` started and
   anything still running for a service the repository no longer has.
4. **Never terminate a backend at random.** `pg_terminate_backend` on a sink's connection makes it
   retry, which is safe (ADR 0002); on a deploy's connection it fails the step in the middle of its
   transaction, which is also safe (nothing is recorded) but stops the release. On someone's psql
   session, ask first.
5. **A query that needs an index** is a migration in a release (ADR 0005), never a
   `CREATE INDEX` typed into production.

## Afterwards

Write down in #streaming-oncall which service held what and why. If a pool size was the problem,
the size is in the service's `main` (`OpenPool(ctx, n)`), and changing it is a release.
