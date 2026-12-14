# ADR 0021: Work that must not run twice at once

Status: accepted (2026-12) for the finance export; proposed (2026-09) for deploy. See "Adoption".

## Context

Some work is correct when run again but not when two copies overlap. Two `streamctl deploy` runs
started together can both see a `go` or live-kind step as pending and both run it before either
records it in `ops_applied` (a `sql` step is protected by its transaction and the unique step
number). Two exports of one day at once are two valid runs, but the later `run_at` may not be the
one that read the later state. A flag row (`running = true`) was tried in another team's code: a
process killed between setting and clearing it left the job "running" until a person cleared it.

## Proposal

1. **Postgres advisory locks** (`pkg/pg`, `lock.go`). A lock is named; `pg.LockKey` maps the name
   to one 64-bit key. It is held by a session, so the server releases it when the holder's
   connection closes: a killed process never leaves it behind.
2. **Taking one.** `pg.TryLock` takes it now or returns `pg.ErrLocked` (a second deploy says
   another is running and stops); `pg.AcquireLock` waits up to a limit; `pg.WithLock` runs a
   function while holding it. A held lock keeps one connection of the pool until `Release`.
3. **Saying who holds it.** `pg.Holder` returns the holder's pid, its `application_name` (the
   service, ADR 0020) and since when; a refusal names them.
4. **Names** are the work and its scope, in the process's namespace, so a sandbox's deploy never
   waits for production's: `deploy/<namespace or "main">`, `finance-export/<day>`,
   `ops/<operation>`.
5. **A lock is not idempotency.** Everything that takes one must still be correct when run again
   later (ADR 0002, 0005); the lock only keeps two copies from overlapping.

## Adoption

- **The finance export** (2026-12): `sy-finance-export` and `streamctl finance export` export a day
  through `finance.ExportLocked`, which holds `finance-export/<namespace or "main">/<day>` with
  `pg.WithLock`, waits up to two minutes for another export of the day, and then names the holder
  (`pg.Holder`). The re-export an ops step runs is one process already and does not take it.
- **`streamctl deploy`** (TryLock per namespace): not yet. Until then, one deploy at a time is a
  convention of the release runbook, and `ops_applied` stops a second run of a step once the first
  has recorded it.
