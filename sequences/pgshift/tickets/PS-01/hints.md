- A release applies each migration with the app's own runner, one `bin/rails db:migrate:up
  VERSION=<v>` per migration, with the `release` environment of `config/processes.yml`; `shiftctl
  release` and `rehearse` do the same locally.
- Every migration inherits `Shift::SafeMigration`, which runs it as numbered steps, records each
  attempt of a step in the shift ledger through a connection of its own, and applies the house's lock
  policy around them. A migration normally runs in one transaction; one with
  `disable_ddl_transaction!` runs its steps one by one on the release connection, so a setting meant
  for one step has to be set and reset on that connection around it.
- In a transaction, a statement that failed leaves the transaction aborted: an attempt can only be
  tried again after rolling back (the whole transaction, or a savepoint).
- At the base a re-run of a migration that did not finish skips every step that has a ledger row,
  whatever its state, so a step that failed is never tried again and the migration is reported as
  applied. The ledger's documentation says a re-run picks the migration up where it stopped.
- `lock_timeout` is what stops a wait for a lock; `statement_timeout` would also stop long work that
  waits for nothing, such as a backfill.
- The month-end export holds one long REPEATABLE READ transaction; `shiftctl hold`, `shiftctl locks`
  and `shiftctl rehearse --hold-lock/--hold-snapshot` reproduce and show the stall.
