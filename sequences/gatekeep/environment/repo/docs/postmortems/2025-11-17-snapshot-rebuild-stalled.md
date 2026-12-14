# 2025-11-17: Snapshot rebuilds stalled behind a migration

Severity: major (no configuration change reached the gateway for 26 minutes; one gateway instance
out of service for 13 of them). Blameless.

## Summary

The release of 2025-11-17 carried migration `db/migrations/0010_token_key_rotation.sql`, which alters
`gk.token_keys`. An `ALTER TABLE` needs the table's exclusive lock, and an operator's `psql`
session had been left open inside a transaction that had read `gk.token_keys` an hour earlier.
The migration waited for that session. In Postgres every later lock request on the table queues
behind a waiting exclusive lock, so the snapshot's own query of `gk.token_keys` waited too, and so
did every rebuild after it (ADR 0001: rebuilds are serialised).

## Impact

- 10:04 to 10:30 UTC: the release did not complete. A limits change deployed by another engineer
  at 10:12 (`--component config`, which does not touch `gk.token_keys`) wrote its rows and
  notified, and its rebuild then waited with the rest: it took effect at 10:30, and its author
  spent the time checking a change that was correct.
- An instance restarted by the host's maintenance at 10:17 had no snapshot until 10:30: it answered
  every request with an error and was out of the load balancer's rotation only because its health
  check failed for an unrelated reason.
- Requests on the other instances were answered from the previous snapshot throughout.

## Timeline (UTC)

- 09:02: an operator opens a transaction in `psql` to compare key rows, and leaves it open.
- 10:04: `gatectl deploy --all`; the schema component starts migration 0010 and waits.
- 10:04 to 10:30: each notification adds a rebuild to the queue; none completes.
- 10:17: an instance restarts and retries its first rebuild every second.
- 10:22: on-call sees the generation unchanged in `GET /admin/snapshot` and finds the waiting
  `ALTER` and the idle transaction in `pg_stat_activity`.
- 10:30: the idle session is terminated; the migration commits; the queued rebuilds run in turn.

## Why

- A session idle in a transaction holds its locks until it ends; nothing ended it.
- The deploy waited with no limit and printed nothing while it waited.
- Health of an instance was "the process answers", not "the process has a snapshot".

## What we changed

- ADR 0018: rebuilds are serialised and the old snapshot serves meanwhile; an instance is in
  service only once its generation is above 0; the snapshot reads whole tables and nothing whose
  size grows with traffic.
- The platform team set `idle_in_transaction_session_timeout` on the operators' role.
- Runbook database.md: no transaction is left open on production; a stalled deploy is read in
  `pg_stat_activity` before anything is restarted.
- Releases whose migrations alter a table the snapshot reads are rehearsed first (`gatectl deploy
  --rehearse` came with the console in 2026-01, ADR 0011).
