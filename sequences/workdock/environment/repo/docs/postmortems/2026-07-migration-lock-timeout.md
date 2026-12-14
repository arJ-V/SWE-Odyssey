# Task changes hung for nineteen minutes during a release (2026-07-21)

Status: final
Duration: 08:41 to 09:00 UTC, 19 minutes
Impact: in every workspace, adding, ticking, renaming and assigning tasks hung and then failed; from
08:44, every other request was slow or timed out too. No data was lost or changed wrongly.

## Summary

The release that brought comments applied `0013_comments.sql`, whose new tables reference `tasks`
and `projects`. Creating a foreign key needs a lock on the referenced table that waits for every
open write transaction on it, and one was open: a `psql` session left idle inside a transaction that
had updated a task. The migration waited, every task write queued behind it, the queued requests
held all of the API's database connections, and the whole API stalled while its health check stayed
green. Migrations that take strong locks now set `lock_timeout`, and on-call's runbook shows how to
find a lock holder in one query.

## Timeline (UTC)

| Time | What | Source |
|---|---|---|
| 08:02 | An engineer working a support ticket opens `bin/dockctl db psql`, starts a transaction and updates one task to reproduce the report, meaning to roll it back | the engineer; `pg_stat_activity.xact_start` seen at 08:58 |
| 08:20 | The engineer leaves for a meeting with the session open | the engineer |
| 08:41 | The release starts: `bin/dockctl deploy --all`; `deps` done, `db` starts `0013_comments.sql`, the first of its two migrations | deploy output |
| 08:41 | `0013` waits for a `SHARE ROW EXCLUSIVE` lock on `tasks`; every new `INSERT` or `UPDATE` on `tasks` queues behind it | `pg_locks`, reconstructed |
| 08:44 | The tenth queued task write takes the API's last pooled connection; all requests now wait for a connection | access log: no command finishes between 08:44 and 09:00 |
| 08:46 | First support report: "the board doesn't save" | support ticket |
| 08:47 | On-call checks `/api/health`: `{"ok": true}` | on-call |
| 08:52 | On-call sees the deploy still in its `db` step and the API's connections all `active`, waiting on `Lock` | `pg_stat_activity` |
| 08:58 | `pg_blocking_pids` names the idle-in-transaction `psql` session; its owner is reached and agrees | on-call |
| 08:59 | `pg_terminate_backend` on that session; its update rolls back | on-call |
| 08:59 | `0013` takes its lock and finishes in under a second; the deploy goes on to `seed` and `build` | deploy output |
| 09:00 | Queued requests complete; the API answers normally | access log |
| 09:03 | `serve` restarted on the new build; comments available | deploy notes |

## What happened

`bin/dockctl db migrate` runs each file in one transaction (`psql -1`, `tools/dockctl/db.mjs`).
`0013_comments.sql` creates `comments` with `task_id ... REFERENCES tasks (id)` and `project_id ...
REFERENCES projects (id)`. Postgres takes `SHARE ROW EXCLUSIVE` on each referenced table to add the
foreign key. That lock conflicts with `ROW EXCLUSIVE`, which every transaction that has written to
the table holds until it ends, and it is queued: once it waits, later writers wait behind it, even
though they do not conflict with each other.

The open session had updated one task at 08:02 and held `ROW EXCLUSIVE` on `tasks` from then on. So
the migration waited, and every request that wrote a task waited behind it, each holding one of the
API's ten connections (`WD_DB_POOL`, `packages/api/src/db/pool.ts`). After three minutes they held all
ten, and requests that only read waited in the pool's queue for a connection that never came back.

`/api/health` answers from the process without touching the database (`routes/health.ts`), so it
stayed green throughout.

## Why it was possible

- **A migration waits for its lock forever by default.** Nothing in the runner or the file bounded
  the wait, so a deploy could hold the database's task writes for as long as anyone kept a
  transaction open.
- **A human transaction stayed open on production.** Reproducing a report by changing production
  data, even with the intent to roll back, is the hand edit ADR 0008 rules out. The rule said what
  not to do; nothing said where to do it instead.
- **The rehearsal could not show it.** `deploy --rehearse` ran `0013` on a fresh copy of production
  the day before, in 0.4 seconds. Nobody else is on the copy, so there are no locks to wait for.
- **Our only health check looks at the process.** It said "ok" for nineteen minutes.

## What went well

- The deploy's output named the migration it was on, which pointed at locks within minutes.
- Because the stuck migration was a single transaction, cancelling or completing it was safe either way.
- The engineer's uncommitted update rolled back with the session: no data to repair.

## Actions

| Action | Where | Owner | State |
|---|---|---|---|
| Migrations that need a strong lock on a busy table start with `SET LOCAL lock_timeout`; a deploy then fails fast and is retried | `docs/runbooks/data-migrations-by-example.md`, "Locks" | platform team | done |
| On-call: how to find what the API is waiting for, and who holds the lock | `docs/runbooks/on-call.md`, "Everything is slow" | on-call rotation | done |
| Health checks the process only; a second check reads as a person | `docs/runbooks/on-call.md`, "The first five minutes" | on-call rotation | done |
| Trying a change "to roll back" happens on a rehearsal copy, never on `workdock` | `docs/runbooks/data-migrations-by-example.md`, "Trying it" | platform team | done |
| Releases say what a rehearsal cannot show | `docs/runbooks/release.md` | platform team | done |
| An idle-in-transaction timeout for human `psql` sessions | the database's configuration (not this repository) | platform team | open |

## Lessons

- A `CREATE TABLE` with a foreign key locks the table it points at. So do `ALTER TABLE` on that table,
  `CREATE INDEX` without `CONCURRENTLY` (which our runner cannot use: every file is one transaction),
  and adding a constraint. The statement may be instant; the wait for its lock is not.
- Lock waits queue: one slow holder blocks everyone behind the waiter, not only the waiter.
- A green health check during an outage is information: the process is fine, look at what it waits
  for.
