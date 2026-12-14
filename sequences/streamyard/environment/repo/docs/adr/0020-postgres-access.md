# ADR 0020: Postgres access

Status: accepted (2026-02). Changelog at the end.

## Context

Every sink, the read API, the export, the ledger and the tools share one Postgres server and one
schema. The failover of January 2026 (docs/postmortems/2026-01-22-postgres-failover.md) showed
pools holding dead connections; the read API's outage of July 2026
(docs/postmortems/2026-07-08-api-pool-exhausted.md) showed a pool with no deadline on getting a
connection. Ad hoc `SET` statements on pooled connections leaked settings into whoever used the
connection next. A failed write was retried for ever whether or not it could ever succeed.

## Decision

1. **One way in.** Code reaches Postgres through `pkg/pg`: `pg.Open(ctx, maxConns)` for a
   process's pool (through `procs.App.OpenPool`, ADR 0017). The pool reads libpq's environment,
   falling back to the issued credentials file (ADR 0014); sets `search_path` to `sy`, where every
   table lives, and `application_name` to the service's name; drops idle connections after a
   minute; and pings the server before it is handed out. Nothing else builds a pool.
2. **Tables come from migrations, rows from code and the ledger** (ADR 0005). No process creates,
   alters or drops a table, an index or a function at run time.
3. **A unit of work is one transaction.** What must land together lands in one transaction:
   `pg.InTx` for the plain case, `pg.Tx` when the work needs options. A sink's transaction holds
   one record or one batch and is kept short, since it holds its row locks until it ends: no
   waiting on people, timers or other consumers inside it. (A transactional sink does wait on the
   broker inside its batch's transaction when it dead-letters, because the letter must be
   acknowledged before the offsets that pass it are written; ADR 0002, 0003.)
4. **Settings are local to a transaction.** A statement or lock timeout is `SET LOCAL`, through
   `pg.TxOptions{StatementTimeout, LockTimeout}`, and ends with the transaction. A session-level
   `SET` on a pooled connection is never used.
5. **Reports read one snapshot.** Code that reads several tables to report on them (a check, an
   export's totals, a tool's summary) should read them in one repeatable-read, read-only
   transaction (`pg.Snapshot`), so the parts agree with each other while sinks keep writing.
6. **Serialization failures and deadlocks are retried by the transaction, not the caller.**
   `pg.Tx` with `Retries` runs the whole function again in a new transaction, with a growing
   pause. The function must be safe to run again from the start.
7. **What an error means is decided once.** `pkg/pg` classifies errors by SQLSTATE:
   - `pg.IsTransient`: the connection or server went away, too many connections, a timeout, a
     serialization failure or deadlock. A later attempt may succeed.
   - `pg.IsDataError`: class 22 (a value the column cannot hold) and class 23 (a constraint
     the row breaks). The same write fails again however often it is tried.
   - neither: a missing table or column, a syntax error. The code or the deployment is wrong;
     no retry and no dead letter will fix it.

   Under the runner every handler error is transient unless the handler wraps it (ADR 0002). A
   handler that wraps a data error as `consume.Permanent(dlq.ReasonInvalid, ...)` says that the
   record, not our schema or our code, is at fault; that is a judgement about the contract, made
   in review, not a reflex. `pg.Describe` gives the one line (SQLSTATE, message, table, column,
   constraint) a log or a letter should carry.
8. **One at a time, when it matters.** Work that must not run twice at once uses a Postgres
   advisory lock (ADR 0021), never a row used as a flag.

## Consequences

- `pg_stat_activity` names the service behind every connection; `application_name` is how on call
  finds who holds a lock or a connection (docs/runbooks/postgres-connections.md).
- A sink's retry loop can tell "try again" from "this will never work" without parsing messages.
- Tests of SQL run against a real server (ADR 0019), with the tree's migrations.

## Changelog

- 2026-02: first version (points 1-3), after the failover.
- 2026-05: `application_name` (point 1).
- 2026-07: points 4-7, after the read API's outage.
- 2026-09: point 8.
