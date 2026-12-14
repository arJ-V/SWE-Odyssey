- `config/database.yml` has a writing role (the primary, through PgBouncer) and a reading role (the
  replica, direct); `ApplicationRecord` connects to both. Today the list actions read the replica by
  hand, everything else reads the primary.
- The replica holds every commit back for a second (`recovery_min_apply_delay`); ADR 0004 still calls it
  synchronous, which it has not been since 2026. Replay can be paused and resumed with `shiftctl lag`
  (the platform's `platform.replay_*()` functions), which makes the lag as long as you need to test.
- Rails' database selector middleware picks the role per request from a resolver context: GET and HEAD
  read, anything else writes and then records a write. Its default context keeps the last write in the
  Rails session (a cookie), which API clients do not send; this app has no session store at all.
- Keys are looked up on the primary; there is more than one web process.
- One GET writes: the invoice PDF stamps `downloaded_at`. In the reading role a write raises
  `ActiveRecord::ReadOnlyError`, and a GET never records a write by itself.
- New columns reach the models only through a regenerated `db/schema_cache.yml`.
- Production is not what the migrations build: the DBAs made credit control's balance cache
  (`customer_balances`) UNLOGGED in 2026. A hot standby cannot read an unlogged table at all (`cannot
  access temporary or unlogged relations during recovery`), so `GET /customers/:id` and the staff credit
  views (a customer's credit, aged debt, the holds worklist), which read the cache, fail once they run on the replica; a database built from the migrations
  (tests, `crateline_test`) does not show it. `\d+ customer_balances` on the primary says so.
