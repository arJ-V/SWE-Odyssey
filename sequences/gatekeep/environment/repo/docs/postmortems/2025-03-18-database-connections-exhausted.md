# 2025-03-18: Database connections exhausted by the child endpoint

Severity: major (deploys and audit writes stalled for 38 minutes; requests unaffected). Blameless.

## Summary

A tenant's new batch job asked the child endpoint (`POST /v1/tokens/child`, ADR 0002) for a fresh
child token for every record it processed, a few hundred a second at its peak. Each mint opens a
database connection, inserts the child into `gk.token_children` and closes it. At that rate the
connections being opened and torn down filled the server's connection limit. Every other client of
the database was refused: the gateway's snapshot rebuilds, its audit writer, `gatectl`, and the
on-call's own `psql`.

## Impact

- 13:02 to 13:40 UTC. Proxied requests were answered normally throughout, from the snapshot the
  gateway already held.
- A policy release deployed at 13:10 did not reach the gateway until 13:41: the rebuild failed with
  `database: ... too many clients` and was retried at the next notification.
- Audit entries were written late (the writer keeps its batch and retries), up to 31 minutes; none
  were lost.
- Many mints were refused with 500 `internal`; the job retried them, which added to the load.

## Timeline (UTC)

- 12:55: the tenant's batch job starts its first full run.
- 13:02: connection count at the server's limit.
- 13:10: policy deploy; `gatectl` cannot connect, then succeeds on retry; the gateway's log shows
  `snapshot: rebuild failed`.
- 13:18: on-call is paged by the platform team's database alert; `pg_stat_activity` shows hundreds
  of short-lived `gatekeep` connections.
- 13:33: the tenant's contact is reached and pauses the job.
- 13:40: connections fall; 13:41 the rebuild succeeds (generation moves).

## Why

- The child endpoint is the gateway's one per-request query, and it had been sized for people
  handing a credential to a subcontractor, not for a job minting per item.
- Nothing limits the endpoint: it is on the `standard` tier, which had no limiter listed.
- Every connection the gateway opened was named `gatekeep`, so the cause took fifteen minutes to
  find among the listener and writers' connections.

## What we changed

- ADR 0016: the proxy path never opens a connection; local routes that write open one per request
  and close it before answering; the long-lived connections are few, named, and listed.
- The tenant's job now mints one child per run and reuses it (ADR 0002 says what a child is for);
  the API reference says so beside the endpoint.
- Runbook database.md: how to read who holds connections, and that a full server is never fixed by
  raising its limit first.
