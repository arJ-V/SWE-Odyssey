- Each process's database URLs live in its entry of `config/processes.yml`; releases use the `release`
  entry, and `config/database.yml` turns the URLs into Rails' two roles.
- On `crateline_tx` (transaction pooling, as `shiftctl pool` and PgBouncer's `SHOW` commands show) a
  client's consecutive transactions run on different server connections: nothing set on a session
  (a `SET`, a session advisory lock, a protocol-level prepared statement) is there in the next
  transaction, and it stays behind for whichever client gets that server connection next. Rails'
  prepared statements and its migration advisory lock both break there.
- The lock policy written for the earlier hung release sets `lock_timeout` on the release session for
  each step of a migration that runs without a transaction; concurrent index builds cannot run inside a
  transaction at all.
- The audit triggers read the actor from the setting `crateline.actor`, which the app sets once per
  request on the session. Three writes skip model callbacks: bulk cancel (`update_all`), the worker's
  reprice (`update_columns`) and the invoice PDF's download stamp (`update_column`, made on the writing
  connection during a GET that otherwise reads the replica).
- The worker serializes invoice numbering with a session-level advisory lock; it stays on the session pool.
- The platform team's transaction pools run `SET idle_in_transaction_session_timeout = 5000` on every server
  connection (PgBouncer's `connect_query`; `SHOW idle_in_transaction_session_timeout` through `crateline_tx`
  says 5s, through `crateline` 0): a transaction left idle for 5 s is ended by the server (25P03,
  FATAL). The lock policy's retry of a transactional migration waits 1, 2, 4 and 8 s between attempts
  inside the migration's transaction, so through the pool the fourth wait kills the release.
- Production audits `feature_flags` with a trigger of its own (`audit_feature_flags`, not in
  `db/audited_tables.yml`); the staff console's flag toggle (`Crateline::Flags.set!`, an upsert) and the
  bank payment import (`insert_all`, `update_all`) skip callbacks too.
- Stock reservations take the house lock per product in web, and pick waves per region and per wave
  (`Warehouse::WavePlanner`, `Warehouse::Waves`); on the transaction pool a session-level advisory lock is
  taken and released on different server connections.
