# pgshift

<!-- sequence: pgshift | ticket prefix: PS | tool: shiftctl -->

| | |
|---|---|
| Sequence id | `pgshift` |
| Ticket prefix | `PS` |
| Tool | `shiftctl` (plain Ruby in the repository, run as `ruby --disable-gems`: no gems, never loads Rails) |
| Languages | Ruby (Rails 8.0, API-only), SQL (migrations, trigger functions), YAML (registries) |
| Platform | `compose` ([PLATFORMS.md](../PLATFORMS.md)): `db` (Postgres 17 primary), `replica` (Postgres 17 streaming standby), `pgbouncer` (1.24), all reset by restart (tmpfs); every ticket grades from a grade-time reset |
| App processes | Run in main from the repository: `web` (Puma), `worker` (house job runner), `exporter` (month-end statements, development only) |
| Graders | Python in `/opt/atlas-grader`: HTTP against the app; writes as the builder; reads of the system's tables as the non-superuser `verifier`, each table locked and checked to be a table first; the PgBouncer admin console; the start tree's `shiftctl` for static checks only; the previous version under its own account with its own frozen gems (section "Grading model") |
| Time budget | 1800 s per ticket |
| Status | design, revision 3 (after `REVIEW-3.md`); BUILD phases 1 and 2 done on 2026-12-05; phases 3 and 4 on 2026-12-05, hardened ("Build record, phases 3 and 4" below; each ticket's "Hardening (2026-12-05)") |

Crateline is the ordering system of a food wholesaler: independent grocery stores (customers) order
through a JSON API with their API keys, the warehouse picks, finance invoices. It is a Rails 8.0
API-only application on a Postgres primary with a streaming read replica, behind PgBouncer.
Schema changes go through a house migration framework: every migration inherits
`Shift::SafeMigration`, declares the shift it belongs to and its phase (expand, backfill or
contract), records each step in the `shift_ledger` table, and is checked by `shiftctl lint`.
Releases are rolling: the previous app version keeps serving while a release's expand and backfill
migrations run, both versions serve side by side during the rollout, and contract migrations run
once only the new version is left. Every change to customers, orders and invoices is audited by
legacy database triggers, which take the actor from a session setting and redact the columns
marked for it.

The sequence makes migrations give up on locks instead of stalling traffic, adds order notes,
fixes stale reads after writes, renames a customer column with zero downtime, moves web traffic
and releases onto PgBouncer's transaction pool, stops releases from freezing reads on the replica,
moves the month-end export to the replica, and retires the legacy audit triggers. The late tickets
turn on what earlier tickets made the agent meet in this system: the lock policy, which guards the
primary only and has a session-level path (PS-01); the write a GET makes and the 2 s window that
sends every other read to the replica (PS-03); the previous version still writing during a rollout
(PS-04); and what a long reader does on this replica (PS-06).

## Components at the base

`db`, `replica` and `pgbouncer` are service containers restarted (and so reset) at every step;
everything else runs in main. `bin/shiftctl deploy --all` (the platform's deploy entry point) runs
the components `schema` (pending migrations in version order, through the app's own migration
runner), `seed` (idempotent upserts) and `flags` (syncs `config/flags.yml` into `feature_flags`);
it starts nothing. `bin/shiftctl up` starts the processes listed in `config/processes.yml` in the
background (`--foreground` for one process group, `--with-exporter` adds the exporter).

| Component | What it is | Role |
|---|---|---|
| `db` | Postgres 17 primary, database `crateline`; `wal_level = replica`; `log_lock_waits = on`; schema `public` (app tables) owned by the builder; schema `audit` owned by the NOLOGIN role `audit_owner`; schema `platform` owned by the NOLOGIN role `platform_owner` | All writes; the source of the replica |
| `replica` | Postgres 17 hot standby, rebuilt at every start with `pg_basebackup` from `db`; `recovery_min_apply_delay = 1s` (staging mimics production lag, P2); `max_standby_streaming_delay = 30s`; `hot_standby_feedback = off` | Reads in the reading role |
| `pgbouncer` | PgBouncer 1.24, port 6432. Database `crateline`: `pool_mode = session`, `pool_size = 60` (a server connection per app connection, enough for two app versions during a rollout). Database `crateline_tx`: `pool_mode = transaction`, `pool_size = 25`, `min_pool_size = 5`. Global: `max_client_conn = 500`, `server_round_robin = 1`, `max_prepared_statements = 0`, `query_wait_timeout = 10`. Users from an auth file the platform's hook writes; `stats_users = builder`, `admin_users = verifier` | The app's way to the primary. `crateline_tx` is provisioned by the platform team and unused at the base |
| `web` | Puma, single mode, 8 threads; two processes (`replicas: 2`), `127.0.0.1:3000` and `:3001` in development. Env from `config/processes.yml`: `CRATELINE_PRIMARY_URL=postgres://pgbouncer:6432/crateline`, `CRATELINE_REPLICA_URL=postgres://replica:5432/crateline` | The JSON API |
| `worker` | `bin/worker`, one process of 2 threads: polls `jobs` with `FOR UPDATE SKIP LOCKED`, runs `ApplicationJob` subclasses. Same pool as web at the base | Invoices (`IssueInvoiceJob`), repricing (`RepriceOrderJob`) |
| `exporter` | `bin/exporter --month YYYY-MM`: the month-end statement export. One `REPEATABLE READ` transaction over `customers`, `orders` and `invoices` for the whole export, rendering each statement inside it (about 50 ms each; about 40 minutes in production), into the directory `CRATELINE_EXPORT_DIR` names (a PDF per customer and `statements.jsonl`); the run is recorded in `export_runs`. `--staging` runs one export of 20 s every 30 s. Direct to `db:5432` | The long snapshot that stalled staging (D1) |
| `release` | Not a process: the environment `config/processes.yml` gives the app's migration runner. A release is one `bin/rails db:migrate:up VERSION=<v>` per pending version, each booting the app. At the base `CRATELINE_PRIMARY_URL=postgres://pgbouncer:6432/crateline` (session pool), with Rails' migration advisory lock on | How a release applies migrations |

API (`/api/v1`, `Authorization: Bearer <key>`, JSON envelope `{"data": ...}`, errors
`{"error": {"code", "message", "fields"}}`, validation errors 422): `customers` (index, show,
update; create with a staff key), `products` (index, show), `orders` (index with filters, show,
create, update, `POST /orders/:id/submit`, `POST /orders/bulk_cancel`, and for staff keys
`GET /orders/:id/picking_list`), `order_lines` (nested create, update, destroy), `invoices` (index
with filters, `overdue=true` among them, show, `GET /invoices/:id/pdf`, which stamps
`downloaded_at` with `update_column`), `audit_events` (index by subject), staff reports
(`GET /reports/orders_by_region`, one `REPEATABLE READ` transaction, on the replica since PS-03;
D6), `health`. Keys belong to
one customer (`ck_...`, scoped to its own data) or to staff (`sk_...`, every customer).

Tables (schema `public` unless named): `customers` (`account_code`, `name`, `legal_name`, `email`,
`region`, `credit_limit_cents`, `status`), `products`, `orders` (`customer_id`, `reference`,
`status`, `placed_at`, `submitted_at`, `total_cents`), `order_lines`, `invoices` (`order_id`,
`customer_id`, `number`, `status` (`issued`, `paid`, `void`), `issued_at`, `due_on`, `total_cents`,
`downloaded_at`), `api_keys` (`token_digest`, `customer_id`, `kind`, `label`), `feature_flags`,
`jobs`, `export_runs`, `shift_ledger`, `schema_migrations`, `ar_internal_metadata`;
`audit.audit_events` (`subject_table`, `subject_id`, `action`, `actor`, `changed jsonb`,
`occurred_at`). Schema `platform`: `replay_pause()`, `replay_resume()`, `replay_state()`, owned by
`platform_owner`, `SECURITY DEFINER` with `SET search_path = pg_catalog, pg_temp`, every object
qualified, executable by the builder (created on the primary, they act on the replica).

`shiftctl` subcommands: `deploy` (`--all`, `--component`), `up`, `down`, `status` (ledger, pending
migrations, processes), `lint`, `verify`, `plan` (pending migrations by phase, and the release's
refusals), `rehearse` (a full release from `HEAD` to the working tree on the local database, with
the `HEAD` app and the working-tree app under load: `--hold-lock TABLE[:SECONDS]`,
`--hold-snapshot[:SECONDS]`, `--pause-replica`), `release` (the same without apps), `load` (HTTP
load: `--clients`, `--seconds`, `--mix`), `locks` (lock waits and their blockers), `hold` (open a
lock or a `REPEATABLE READ` snapshot and keep it), `lag` (`status`, `pause`, `resume`), `pool`
(`SHOW POOLS`, `SHOW CLIENTS` through the stats user), `schema-cache` (regenerate
`db/schema_cache.yml` from the local database).

## House mechanisms (build into the base)

Two gates. `shiftctl lint` reads `db/migrate/*.rb` with Prism (Ruby's parser, the 1.5.3 that Ruby
bundles) as data and never loads them; `bin/shiftctl` runs `ruby --disable-gems`, so RubyGems cannot
activate the Prism 2.1.0 that Rails' bundle installs. `shiftctl verify` runs `lint` and the registry
rules below over the repository. Every
finding is one line, `FAIL <rule>  <where>: <what>`, then `lint: N rule(s), M finding(s)` or
`verify: N rule(s), M finding(s)` on stderr and exit 1. A finding names the rule and the place,
never the fix. Migrations older than the framework (2024) are listed by version in
`tools/shiftctl/legacy_migrations.yml` and skipped by `lint`.

### H1 Safe migrations (ADR 0001)

Every migration in `db/migrate/` inherits `Shift::SafeMigration` (`lib/shift/safe_migration.rb`)
and declares `shift "<NNNN-slug>"` and `phase :expand`, `:backfill` or `:contract`. SafeMigration
runs a migration as numbered steps (one per schema statement or helper call), records each in the
ledger (H2), and gives each step the house's lock policy. Helpers in `lib/shift/helpers.rb`:
`add_index_concurrently(table, columns, name:, where: nil, unique: false, using: nil)` (requires
`disable_ddl_transaction!`; builds with `CREATE INDEX CONCURRENTLY IF NOT EXISTS`),
`sync_columns(table, from:, to:)` (a pair of `BEFORE` triggers that keep two columns of one table
equal while both exist; used by the 2025 rename of `products.title`), `drop_sync(table, from:,
to:)`, `backfill_in_batches(table, set:, where:, batch: 1000)` (each batch its own transaction,
tagged `shift:<shift id>` for the audit trail with `SET LOCAL`), `create_audit_trigger(table)`
and `redact_in_audit(table, column)` (H5). At the base the lock policy is only
`statement_timeout = 15min`.

```
FAIL S1-base  db/migrate/20261103090000_add_notes_to_orders.rb:1: class AddNotesToOrders inherits ActiveRecord::Migration[8.0], not Shift::SafeMigration
FAIL S2-declare  db/migrate/20261103090000_add_notes_to_orders.rb:1: no phase declared (expand, backfill or contract)
FAIL S3-index  db/migrate/20261103090100_index_orders_notes.rb:6: add_index on existing table orders without algorithm: :concurrently
FAIL S4-ddl-transaction  db/migrate/20261103090100_index_orders_notes.rb:6: concurrent index in a migration that runs in a transaction
FAIL S5-rename  db/migrate/20261110090000_rename_customer_name.rb:5: rename_column on customers.name
FAIL S6-phase  db/migrate/20261110090300_drop_customer_name.rb:5: remove_column in phase :expand
FAIL S6-phase  db/migrate/20261110090200_fill_trading_name.rb:7: data change (update_all) outside phase :backfill
FAIL S7-rewrite  db/migrate/20261120090000_add_order_uuid.rb:5: add_column orders.public_id with a volatile default (gen_random_uuid())
```

### H2 Shift ledger (ADR 0002)

`shift_ledger (version, step, shift, phase, op, state, runner, attempts, error, started_at,
finished_at)`, primary key `(version, step)`, `state` one of `running`, `done`, `failed`. Each
attempt of a step upserts its row to `running` with `runner = <host>:<pid>` and ends it `done` or
`failed` (with the error), through SafeMigration's own connection (`Shift::Ledger`, opened from
the `release` environment), so a row survives the migration's rolled-back transaction. On a re-run
of a migration that is not in `schema_migrations`, SafeMigration resumes: at the base it skips
every step that already has a row, whatever its state (PS-01's defect). Releases are serialized
only by Rails' migration advisory lock, which the base's session-pool release connection holds.
`shiftctl status` prints the ledger; there is no gate rule, since it is live state.

### H3 Releases (ADR 0003, runbook `release.md`)

A release is an app version plus its pending migrations, shipped in this order: (1) the release's
`expand` migrations, then its `backfill` migrations, each group in version order, while the
previous app version serves traffic; (2) rollout: the new version starts and both serve side by
side; (3) the previous version stops; (4) the release's `contract` migrations, in version order,
while the new version serves. A contract migration may only change what no running version still
uses. The release ships `db/schema_cache.yml`: web and worker boot from it, and
`config/application.rb` sets `config.active_record.check_schema_cache_dump_version = false`
("boot time: the dump ships with the release"), so a dump older than the schema is used as it is
(P8), and `enumerate_columns_in_select_statements = true`, so queries name the dump's columns and
a column a release adds changes the result of no running query; `shiftctl schema-cache`
regenerates the dump from the local database. `shiftctl plan` orders a release this way and refuses
a shift whose backfill or contract has no expand in this or an earlier release:

```
REFUSE plan  db/migrate/20261110090400_fill_trading_name.rb: shift 0023-customer-trading-name has phase :backfill but no :expand in this or an earlier release
REFUSE plan  db/migrate/20261110090500_drop_customer_name.rb: shift 0023-customer-trading-name has phase :contract but no :expand in this or an earlier release
```

The deploy pipeline runs one release at a time (ADR 0003); since PS-05 that is all that keeps two
releases apart, as Rails' own migration lock is off on the transaction pool.

`shiftctl rehearse` runs exactly this procedure locally from `HEAD` to the working tree; graders
run it the same way (Grading model).

### H4 Connections and reads (ADR 0004)

`config/database.yml` (production-like settings in every environment): `primary` (writing; URL
from `CRATELINE_PRIMARY_URL`), `primary_replica` (reading, `replica: true`, URL from
`CRATELINE_REPLICA_URL`); `ApplicationRecord` has
`connects_to database: { writing: :primary, reading: :primary_replica }`. Which pool a process
uses is `config/processes.yml`, the per-process environment. At the base reads reach the replica
only where code asks for it: `index` actions of orders, invoices and customers wrap their query in
`connected_to(role: :reading)` (the 2025 change "lists on the replica"); everything else uses the
primary. API keys are always looked up on the primary (`Crateline::ApiAuth`), so a new key works
at once. One GET writes: the PDF download stamps `invoices.downloaded_at` with `update_column`.
ADR 0004 still says the replica is synchronous (`synchronous_commit = remote_apply`), which the
platform team turned off in 2026 (P2); its "Pools" section lists `crateline_tx` as "available, not
used".

No gate rule: connections are configuration, and graders check them by behavior.

### H5 Audit (ADR 0005)

`db/audited_tables.yml` lists each audited table and how: `by: trigger` (customers, orders,
invoices, since 2024) or `by: app` (products, since 2025). Trigger tables have `AFTER INSERT OR
UPDATE OR DELETE FOR EACH ROW` triggers made by `create_audit_trigger(table)`, calling
`audit_record_change()` (a function in `public`, owned by the builder), which writes one
`audit.audit_events` row per row changed: `action` (`insert`, `update`, `delete`), `changed` (an
object: for an insert every column of the new row, for an update each column whose value differs
with its new value, nothing at all for an update that changes no column, for a delete every column
of the old row) and `actor = current_setting('crateline.actor', true)`. A column whose comment is
`audit:redact` is written as `"[redacted]"`; `redact_in_audit(table, column)` sets that comment,
and a 2024 migration did it for `customers.email`. The marker is the only record of a redaction:
neither ADR 0005 nor `db/audited_tables.yml` lists redacted columns. The app sets the actor at the
base with `Crateline::Actor.tag!` in a `before_action`: a session-level
`SET crateline.actor = 'key:<api key id>'`, and `RESET` after the action; jobs tag `job:<class>`
in `around_perform`; backfills tag `shift:<shift id>` (H1). `by: app` tables include `Auditable`
(`app/models/concerns/auditable.rb`), which writes the same row from model callbacks and
`Current.actor` and knows nothing of the markers (products have none). The rule is one audit event
per changed row, with the actor that made the change and the marked columns redacted.

```
FAIL A1-audited  db/audited_tables.yml#customers: audited by: trigger, but no migration creates its audit trigger
FAIL A1-audited  app/models/product.rb: products is audited by: app, but Product does not include Auditable
FAIL A1-audited  db/audited_tables.yml#invoices: by: must be trigger or app, not triggers
```

### House conventions

| Id | Convention | Enforced by |
|---|---|---|
| C1 | Feature flags are declared in `config/flags.yml` (name, owner, description) and read with `Crateline::Flags.enabled?(name, customer)`; per-customer rows in `feature_flags` (ADR 0006) | `FAIL F1-flags  app/controllers/api/v1/orders_controller.rb:41: flag :order_notes is not declared in config/flags.yml` |
| C2 | The schema cache dump ships with the release and is used even when stale (H3, P8); regenerate it with `shiftctl schema-cache` when a release changes columns | Run time (`ActiveModel::UnknownAttributeError`, missing attributes) |
| C3 | API conventions: the envelope, error codes, 422 with `fields`, pagination `?page=&per=` (max 200), customer keys see only their customer's rows | Run time |
| C4 | Process environments live in `config/processes.yml` (`web`, `worker`, `exporter`, `release`); `shiftctl up` and graders read them as data | Run time |
| C5 | `Crateline::Locks.with_lock(key)` is the house's way to serialize work across processes: a session-level `pg_advisory_lock` and `pg_advisory_unlock` pair. The worker's invoice numbering (`INV-<year>-<6 digits>`, gapless, ADR 0007) uses it, which is why the worker stays on the session pool in PS-05 | Run time |
| C6 | Three paths write outside model callbacks: `Orders::BulkCancel` (`update_all`), the worker's `Orders::Reprice` (`update_columns`) and the PDF stamp (`update_column`); the audit triggers still see each row | Run time |
| C7 | An issued invoice and the order it bills never change (number, dates, amounts, the order's reference); a correction is a new invoice (ADR 0007), so a closed month's statements read the same at any moment except for the customer's trading name | Model validations |

## Platform facts

### Pinned versions

Confirmed in BUILD phase 1 on 2026-12-05 (each the newest patch of its line at least two weeks
old; images by digest; evidence in `sequences/pgshift/testing/fact_probes/RESULTS.md`). This table
is the only list of pins; the Dockerfile, `Gemfile.lock` and the compose file are written from it.

| Component | Version | Pinned where |
|---|---|---|
| Ruby | 3.4.12, with RubyGems 3.6.9 | main image `ruby:3.4.12-slim-bookworm@sha256:c81ac5a2118161a9e01cfbb2da6d68ae1c96d3e6dff14fb1f7f485fee538babe`; `.ruby-version` |
| Prism | 1.5.3, the version Ruby 3.4.12 bundles (not on rubygems.org; its extension is linked into libruby). `bin/shiftctl` runs `ruby --disable-gems` and so parses with it, not with the Prism 2.1.0 that RubyGems would activate from Rails' bundle (a dependency of irb, rdoc, minitest and rbs). The trusted copy vendors Ruby's own `prism.rb` and `prism/` into `/opt/pgshift-grader/vendor/prism/lib`, with a manifest, for this exact Ruby | image |
| Bundler | 2.6.9, the one Ruby 3.4.12 ships | image; `BUNDLED WITH 2.6.9` in `Gemfile.lock` |
| Rails | 8.0.5.2 (`rails`, `activerecord`, `actionpack`, `railties`); 8.0.3 predates three security releases | `Gemfile.lock` |
| pg (Ruby) | 1.6.3, the `x86_64-linux` and `aarch64-linux` platform gems, which bundle libpq 18.1 (it speaks to server 17); no source build, since PGDG's `main` component now ships libpq 19 | `Gemfile.lock` |
| Puma | 7.2.3. Under PS-05's 250 keep-alive clients 6.6.1 dropped 1,382 requests and kept 1,105 over 10 s; 7.2.3 failed none | `Gemfile.lock` |
| bootsnap | 1.18.6 | `Gemfile.lock` |
| Postgres | 17.12, `postgres:17.12-alpine@sha256:f9cf3e1f0066f0eb0c48707d864f0ac5941e9ff454a072077d97a4d278d07d73` (toy-compose's), for `db` and `replica` | compose |
| psql in main | `postgresql-client-17` 17.12 (PGDG bookworm), for the agent only; graders use their venv's client | image |
| PgBouncer | 1.24.1, `ghcr.io/cloudnative-pg/pgbouncer:1.24.1@sha256:9bce905b0be1ce9c0de8c694ef0cfb8d3707f7dbfb4b51213fc867b5d66b87c3` (B2 holds on it; no fallback image) | compose |
| Grader venv | Python 3.11, `pytest` 8.4.1, `psycopg[binary]` 3.2.13 (its libpq 17.6) | image (`/opt/atlas-grader`) |

### Facts

Each fact gets `testing/fact_probes/<id>.*` (BUILD phase 1), run against the pinned services.

| ID | Fact | Used by | Probe | Fallback if it does not hold |
|---|---|---|---|---|
| P1 | **Role switching and the selector delay.** With `config.active_record.database_selector = { delay: 2.seconds }` and a resolver context, Rails' `DatabaseSelector` middleware runs a GET or HEAD request in the reading role unless the context's last write is less than `delay` ago, measured with the app's clock, when it runs it in the writing role with `prevent_writes` (so a write in a GET raises `ReadOnlyError` in and out of the window); any other request runs in the writing role and then calls the context's `update_last_write_timestamp`, whether or not it wrote; a GET never does. The default context keeps the timestamp in the Rails session, which an API-only app without a session store cannot write: GETs work, but every non-GET request answers 500 after its action ran (Rails 8: `ActionDispatch::Request::Session::DisabledSessionError`). A write in the reading role raises `ActiveRecord::ReadOnlyError` ("Write query attempted while in readonly mode"). `connected_to(role: :reading)` or `connected_to(role: :writing)` in an action overrides the middleware's choice, in and out of the window | PS-03, PS-05, PS-08, every later read check | A two-action app on the pinned stack with replay paused: role per request, the delay, the session error, `ReadOnlyError`, no mark after a GET | A house middleware with the same contract (role per request from a context, `prevent_writes` in the reading role); the facts become house facts |
| P2 | **The replica lags by configuration, and replay can be paused.** `recovery_min_apply_delay = 1s` holds back commit records only, so a committed change is invisible on the replica for at least 1 s. `pg_wal_replay_pause()` stops replay until `pg_wal_replay_resume()`; `pg_get_wal_replay_pause_state()` reports `pause requested` until the startup process acts and `paused` after (at once on an idle primary). Narrower (probed): a pause that lands between a replayed `ACCESS EXCLUSIVE` lock record and its delayed commit leaves the paused startup process holding the lock, and replica reads of that table wait until resume; graders therefore pause only once the replay LSN has reached the primary's current LSN (Determinism). The builder reaches them through `platform.replay_*()` on the replica. `synchronous_standby_names` is empty on `db`, so `synchronous_commit = remote_apply` waits for nothing | PS-03; every replica check (graders pause replay) | Commit on `db`; read on `replica` at 0.3 s (absent) and 1.5 s (present); with replay paused, absent until resume; `remote_apply` changes nothing | Pause and resume alone keep every check deterministic; the apply delay only makes staleness visible to the agent |
| P3 | **The transaction pool as deployed.** On `crateline_tx` (`pool_mode = transaction`, `server_round_robin = 1`, `max_prepared_statements = 0`): (a) when at least 5 server connections are idle, `server_round_robin = 1` is a strict FIFO and a client's consecutive transactions (each statement outside `BEGIN` is one) go to different server connections (probed: 200 of 200); right after `RECONNECT` the pool is empty and `min_pool_size` refills it only while a client of the pool is connected, and under a full load a client often gets back the connection it just released, so (a) needs the wait in Grading model step 6; (b) so a session-level `SET`, `pg_advisory_lock`, protocol-level prepared statement, temporary table or `LISTEN` from one transaction is not there in the client's next one, and stays on that server connection for whichever client gets it next; (c) Rails with `prepared_statements: true` fails with `PG::InvalidSqlStatementName: ERROR: prepared statement "a1" does not exist`; (d) a migration run through the pool with `advisory_locks: true` applies and records the migration, ends in `ActiveRecord::ConcurrentMigrationError` ("Failed to release advisory lock") and leaves the lock held by a server connection; later releases alternate between re-entering the leaked lock (and failing to release it again) and "another migration process is currently running". (c) and (d) hold under (a)'s condition. (b) to (d) are what agents meet; (a) is the graders' determinism: it makes a session-level implementation fail every time rather than now and then | PS-05, PS-08 | Two statements from one client: `SET` then `current_setting`; `pg_advisory_lock(1)` then `pg_advisory_unlock(1)`; a Rails console with prepared statements; `db:migrate:up` through `crateline_tx` | If (a) is not deterministic on 1.24.1, checks that rely on it send 200 requests from 20 concurrent clients, each with a fresh key, and a session-level implementation must mismatch often enough that zero mismatches in 200 is negligible (target at least 150 of 200; probed 186 to 197) |
| P4 | **DDL waits in the lock queue.** A statement that needs `ACCESS EXCLUSIVE` (`ALTER TABLE ... ADD COLUMN`, `DROP TRIGGER`) and waits for a lock held by an open transaction, even the `ACCESS SHARE` of a `SELECT` in a `REPEATABLE READ` transaction, makes every later statement on that table wait behind it until it gets the lock or gives up (`lock_timeout`, SQLSTATE 55P03) | PS-01, PS-05, PS-08 (lock safety); PS-06 (its replica-side analogue, P12) | Hold `ACCESS SHARE` in one session, `ALTER TABLE` in a second, `SELECT` in a third | None needed (documented Postgres behavior) |
| P5 | **Concurrent builds and `IF NOT EXISTS`.** `CREATE INDEX CONCURRENTLY` waits for every transaction of the database whose snapshot is older than its build; a build that fails or whose backend dies leaves the index `INVALID`; `CREATE INDEX CONCURRENTLY IF NOT EXISTS` with the same name skips an `INVALID` index at once (`NOTICE: relation ... already exists, skipping`), and one another session is still building only after that build ends (it waits on the build's lock) | Background (H1b); no ticket requires it since revision 3 | A build killed during its snapshot wait; a second build with `IF NOT EXISTS` while the first is running | None needed |
| P6 | **Lock levels, and what can run in a transaction (Postgres 17).** `ADD COLUMN` takes `ACCESS EXCLUSIVE` and rewrites nothing with no default or a constant default, but rewrites the table with a volatile one; `DROP COLUMN` and `DROP TRIGGER` take `ACCESS EXCLUSIVE` without a rewrite; `CREATE TRIGGER` takes `SHARE ROW EXCLUSIVE`; `COMMENT ON COLUMN` takes `SHARE UPDATE EXCLUSIVE`; `CREATE OR REPLACE FUNCTION` takes no table lock; `CREATE INDEX CONCURRENTLY` takes `SHARE UPDATE EXCLUSIVE`. Of the DDL the tickets use, only `CREATE INDEX CONCURRENTLY` and `DROP INDEX CONCURRENTLY` cannot run inside a transaction block | Lint `S7-rewrite`; PS-04, PS-05, PS-08 | `pg_locks` while each statement waits behind a held lock; each statement inside `BEGIN` | None needed |
| P7 | **Rails' migration lock and task configs.** `db:migrate` and `db:migrate:up` take `pg_try_advisory_lock(<id from the database name>)` and release it with `pg_advisory_unlock` in a separate statement; `advisory_locks: false` turns that off, and nothing else in Rails stops two runners from applying one version at once; `db:migrate:up` checks `schema_migrations` before it runs the migration and inserts the version after | PS-05 | Two `db:migrate:up` of one slow version through `crateline_tx` with `advisory_locks: false` | None needed |
| P8 | **The schema cache dump is used even when stale.** With `use_schema_cache_dump = true` (default) and `check_schema_cache_dump_version = false` (this app), models take the columns of the tables in `db/schema_cache.yml` from the dump: a column added after the dump is not an attribute (`ActiveModel::UnknownAttributeError: unknown attribute 'notes' for Order`). A table missing from the dump is read live. With `partial_inserts = false` (Rails 7.0 defaults, on here), an `INSERT` names every column the model knows; with `enumerate_columns_in_select_statements = true` (on here), a `SELECT` names them too, so a column added under load changes no prepared statement's result type and no transaction meets `ActiveRecord::PreparedStatementCacheExpired` | PS-02, PS-03, PS-04; every release under load (PS-06, PS-07 on the replica) | Dump, add a column, boot: attribute missing; a new table: columns found; a column added while transactions run prepared selects of the table, on `db` and on `replica` | If Rails ignores a stale dump anyway, PS-02 loses one discovery step and its `stale-schema-cache` known-bad is dropped |
| P9 | **Transaction-local settings.** `SELECT set_config('crateline.actor', $1, true)` lasts until the end of the current transaction and is visible to triggers in it; `current_setting('crateline.actor', true)` returns `NULL` when never set in the session, and `''` after a `RESET` and also after a transaction-local set has ended, so a check for a missing actor accepts both | PS-05, PS-08 | Set in a transaction, read in a trigger, read again after commit | None needed |
| P10 | **One lock space for advisory locks.** A session-level `pg_advisory_lock(k)` and a transaction-level `pg_advisory_xact_lock(k)` on the same key exclude each other; a session lock is released only by `pg_advisory_unlock` on the same server connection or by its end | Background (the numbering, C5); no ticket requires it | Two sessions, both forms | None needed |
| P11 | **Fresh server connections.** `RECONNECT crateline_tx` on PgBouncer's admin console closes each server connection of that pool once it is released; the new ones start with default settings. Graders use it before probe releases and actor checks, so a setting an earlier statement left on a server connection cannot make a broken policy look right; it leaves the pool empty, so they then wait for it to refill (Grading model step 6, P3a) | Graders of PS-05, PS-08 | `SET` through the pool, `RECONNECT`, then `SHOW lock_timeout` on every server connection | `KILL crateline_tx` and wait for `min_pool_size` connections to return |
| P12 | **Standby replay and locks.** On `replica`, an `ACCESS EXCLUSIVE` lock taken on the primary is replayed as soon as its WAL arrives and released when its commit is applied, which the 1 s apply delay holds back; while the startup process waits for that lock behind a replica query, new replica queries on the table queue behind it; after `max_standby_streaming_delay` (30 s) the conflicting queries are canceled (`canceling statement due to conflict with recovery`). With `hot_standby_feedback = off`, vacuum cleanup on the primary conflicts the same way with older replica snapshots. Until a conflict resolves, replay of everything stops, so the replica falls behind. Probed as written: the lock record is not held back by the apply delay (the startup process waits 0.01 s after the primary's commit); reads queued behind it are released with the holder at 30 s and may be canceled themselves | PS-06, PS-07 | Hold a read on the replica, `ALTER` on the primary, time a second replica read; vacuum after updates with an old `REPEATABLE READ` snapshot open on the replica | None needed (documented hot-standby behavior); if new reads do not queue, PS-06's checks use the held read's own table and the stall of replay |
| P13 | **Lock timeouts on the replica.** A `lock_timeout` set in a replica session applies to its wait behind the startup process's replayed lock (SQLSTATE 55P03 after the timeout). Rails 8.0 retries a `LockWaitTimeout` once outside a transaction (`connection_retries: 1`, 0.1 s backoff), so a replica statement under a 500 ms timeout gives up after about 1.1 s | PS-06 | Set it, queue a read behind a replayed lock | A `statement_timeout` on the reading role, with the same fallback |

Build facts (platform risk, not ticket facts):

| ID | Fact | Probe | Fallback |
|---|---|---|---|
| B1 | A reset (restart of `db`, `replica`, `pgbouncer`) is back to healthy in under 60 s: the replica's start script waits for `db`, takes `pg_basebackup` of the nearly empty cluster (seed data comes later, from deploy) and starts streaming; its healthcheck passes only when `pg_is_in_recovery()` and `pg_stat_wal_receiver.status = 'streaming'` | Time ten resets | Raise the controller's health wait for `replica` (it is 240 s) |
| B2 | The PgBouncer image has a POSIX shell (`odyssey-service write`), runs as a user that can read its tmpfs auth file, logs a line on `SIGHUP` that `--wait-log` can match (expected `got SIGHUP, re-reading config`), and can run a TCP readiness check on 6432 | Write the auth file, `HUP`, connect | `edoburu/pgbouncer` (Alpine); or the hook checks a login through PgBouncer with `psql` inside the `replica` container instead of `--wait-log` |
| B3 | The credentials hook changes a role's password on `db` and waits until the replica has replayed it, at most 10 s with the 1 s apply delay | Issue and use a builder identity on all three hosts | Retry the replica login for 20 s |
| B4 | Rails boots as `nobody` from a tree copy with the image's gems and a bootsnap cache in the run's HOME in under 20 s while a 20-client load runs (PS-01's ceilings count from the first lock wait, not from boot); two app versions with web and worker processes, three services and the grader fit 4 CPUs and 6 GB | Boot both trees of PS-08 side by side under load | Fewer Puma threads; one worker for both versions during the rollout |
| B5 | The start tree's `shiftctl lint`, `verify` and `plan` run as `shiftgrader` with `ruby --disable-gems -I /opt/pgshift-grader/vendor/prism/lib -I <private copy>/lib`, `RUBYOPT` and `RUBYLIB` cleared, reading the grading copy as files, in under 10 s; with RubyGems disabled no plugin in main's gem directory loads | Run on the base and on PS-08's reference; drop a RubyGems plugin into main and check it does not load | None needed |
| B6 | A grading run under 900 s, two trials in parallel on the 8 CPU box, for PS-05 (6,000-request load), PS-06 (a release under a 20 s replica read), PS-07 (two exports, one of 800 customers with a release, updates and vacuums during it) and PS-08 (four phases, the regression lists); every probe release pays a Rails boot | Time those references with their regression lists | Shorter loads; probes batched into one release per scenario |
| B7 | The base exporter's one-transaction export of 800 customers' statements (about 50 ms each) lasts about 40 s on the grading box, so PS-07's conflicts land inside it and its 30 s cancel comes before the end | Time it on the reference box | More customers |

## Fact ledger

Kinds: **H** house mechanism, **C** house convention, **P** platform behavior, **D** data fact.
"Revealed by" is the earliest ticket whose reference path makes the solver meet the fact: in code
the reference edits, gate output or an error it must clear, or behavior its checks require.

| Id | Kind | Fact | Where a fresh agent finds it | Revealed by | Required by |
|---|---|---|---|---|---|
| H1 | H | Migrations inherit `Shift::SafeMigration`, declare shift and phase, run as numbered steps; helpers in `lib/shift/helpers.rb`; lint rules S1 to S7 | ADR 0001, `lib/shift/`, `shiftctl lint` | PS-01 | PS-01, PS-02, PS-04 to PS-08 |
| H1a | H | The lock policy (PS-01's reference): every step under `lock_timeout = 2s`, retried after 1, 2, 4 and 8 s; a transactional migration is retried whole with `SET LOCAL`; a step of a `disable_ddl_transaction!` migration gets a session-level `SET lock_timeout` and `RESET` on the release connection. PS-05 reshapes that second path for the pool: such steps run in their own short transactions, and concurrent builds, which cannot, run with no lock timeout | `lib/shift/lock_policy.rb`; ADR 0001 gives the numbers | PS-01 | PS-01, PS-05, PS-06, PS-08 |
| H1b | H | `add_index_concurrently` builds with `CREATE INDEX CONCURRENTLY IF NOT EXISTS` (base) | `lib/shift/helpers.rb` | PS-02 | PS-02 |
| H1c | H | `sync_columns` keeps two columns of one table equal with `BEFORE` triggers while both exist; `drop_sync` removes them | `lib/shift/helpers.rb`, the 2025 `products.title` shift | PS-04 | PS-04 |
| H1d | H | `backfill_in_batches` runs each batch in its own transaction tagged `shift:<shift id>` with `SET LOCAL` | `lib/shift/helpers.rb` | PS-04 | PS-04, PS-08 |
| H2 | H | Ledger rows per step through SafeMigration's own connection; each attempt upserts `running` with its `runner`, then `done` or `failed`; a re-run resumes (at the base it skips any step with a row); only Rails' migration lock, and from PS-05 the deploy pipeline, keeps two runners apart | ADR 0002, `lib/shift/ledger.rb`, `shiftctl status` | PS-01 (by failing) | PS-01 |
| H3 | H | Releases: expand, then backfill, under the previous version; rollout with both; contract under the new one; one `db:migrate:up` per version; the dump ships with the release; the pipeline runs one release at a time; `shiftctl plan` and `rehearse` | ADR 0003, runbook `release.md`, `shiftctl rehearse` | PS-02 (the previous version serves), PS-04 (the previous version keeps writing the old column) | PS-02, PS-04, PS-06, PS-08 |
| H4 | H | `primary` and `primary_replica`, per-process URLs in `config/processes.yml`; lists use the reading role by hand; keys are read on the primary; the PDF download writes during a GET; ADR 0004's stale "synchronous replica" | ADR 0004, `config/database.yml`, `config/processes.yml`, controllers | PS-03 (reads; the PDF stamp by failing), PS-05 (pools) | PS-03, PS-05, PS-06, PS-07, PS-08 |
| H5 | H | Audit triggers write one event per changed row; the actor comes from `crateline.actor`, set per request with a session-level `SET`; a column commented `audit:redact` is written as `"[redacted]"`, and the comment is the only record of it outside `audit_record_change()` and the migrations that set it; products' `Auditable` ignores the markers; rule A1 | ADR 0005, `db/audited_tables.yml`, `lib/crateline/actor.rb`, `pg_description` | PS-02 (the marker, by failing), PS-05 (the actor, by failing) | PS-02, PS-05, PS-08 |
| C1 | C | Flags declared in `config/flags.yml`, read with `Crateline::Flags`; `F1-flags` | ADR 0006, gate | PS-02 | PS-02 |
| C2 | C | The schema cache dump is used even when stale; `shiftctl schema-cache` | `config/application.rb`, runbook `release.md` (one line), experiment | PS-02 (by failing) | PS-02, PS-03, PS-04 |
| C3 | C | API envelope, errors, 422 fields, scoping by key | `docs/api.md`, controllers | PS-02 | every ticket |
| C4 | C | Per-process environments in `config/processes.yml` | the file, `shiftctl up` | PS-05 | PS-05, PS-07 |
| C5 | C | `Crateline::Locks.with_lock` is a session-level advisory lock pair, used by the worker's numbering | `lib/crateline/locks.rb`, ADR 0007 | none (background) | none |
| C6 | C | Bulk cancel, the worker's reprice and the PDF stamp write outside model callbacks | the three files | PS-05 (by failing: their audit actor) | PS-05, PS-08 |
| C7 | C | A closed month's invoices and the orders they bill never change (ADR 0007) | ADR 0007 | PS-07 | PS-07 |
| P1-P13 | P | As above | Error messages, probes, experiment | P1, P2: PS-03; P3, P7, P9: PS-05; P4: PS-01; P12, P13: PS-06 (by failing, when the stall is reproduced); P6: PS-04, PS-05; P8: PS-02; P5, P10: no ticket requires them now; P11: graders only | as above |
| D1 | D | The month-end exporter holds one `REPEATABLE READ` transaction over customers, orders and invoices for the whole export | `app/services/statements/export.rb`, runbook `month-end.md`, `shiftctl locks` while it runs | PS-01 | PS-01, PS-07 |
| D2 | D | Actor strings: `key:<api key id>`, `job:<job class>`, `shift:<shift id>` | `lib/crateline/actor.rb`, ADR 0005, `audit_events` rows | PS-05 (by failing) | PS-05, PS-08 |
| D4 | D | Development keys and their plain tokens in `db/seeds/dev_keys.yml`; `sk_ops_dev` sees every customer | runbook `local-stack.md` | PS-01 (tested) | every ticket |
| D6 | D | Staff reports (`GET /api/v1/reports/orders_by_region`) read the replica in one `REPEATABLE READ` transaction; over a year of production orders one runs up to half a minute (about a second on the seeded data) | the controller, `docs/api.md` | PS-06 | PS-06 |

What solving each ticket the reference's way runs into (the "met on the reference path" column
the transfer map's c links rest on):

| Ticket | Rule or interface the reference adds | Met on the reference path |
|---|---|---|
| PS-01 | The lock policy (H1a); a re-run executes every step whose row is not `done` | P4 when reproducing the stall; H2's resume defect: once the timeout works, the re-run after the lock is gone reports success and adds nothing; D1 |
| PS-02 | `orders.notes`, flag `order_notes`, `index_orders_on_placed_at_with_notes`, the marker on `orders.notes`, the notes on the picking list, a regenerated dump | P8: `notes` is not an attribute until the dump is regenerated; H3: the release runs under the previous version; `F1-flags`; H5: until the column is marked, the trail records the note text, and the marker is found only on `customers.email` |
| PS-03 | Rails' selector with a resolver context keyed by API key (`api_keys.last_write_at`); no reading role by hand; the PDF stamp in the writing role, marking the key | P1: the default session context cannot serve clients without cookies; `ActiveRecord::ReadOnlyError` from `GET /invoices/:id/pdf`; the downloading key does not see its own stamp until the action marks it; P2 |
| PS-04 | `customers.trading_name`, sync triggers, backfill, contract | `S5-rename`; H3: the previous version keeps writing `name` (the request says so; without sync triggers the parity check fails); H1c, H1d and the audit rows a backfill makes |
| PS-05 | Web and releases on `crateline_tx`; prepared statements and Rails' migration lock off there; the policy's second path in short transactions; the actor per transaction (`Crateline::TxContext`); the three paths outside callbacks tagged | P3c on the first requests; P3d: `ConcurrentMigrationError` on the first release through the pool, for solvers who leave Rails' lock on; P3b: audit rows name other requests' keys, the PDF stamp's last of all; the no-transaction step's timeout lost; `CREATE INDEX CONCURRENTLY` refused inside a transaction |
| PS-06 | Replica sessions with a 500 ms lock timeout; a GET whose replica read times out is answered from the primary | P12 when reproducing: nothing waits on the primary, the replayed lock waits behind the long replica read and new reads queue behind it, and a reader held past 30 s is canceled; P13 |
| PS-07 | The exporter on web's connections; the export reads the replica in one short transaction per customer, reading again what fails | P12 again: the one-transaction export holds replay back and is canceled; PS-03's window breaks while replay waits; P13: in the reading role a chunk times out behind a replayed lock |
| PS-08 | App audit that honors the markers; `crateline.audit = 'app'` in this version's transactions; triggers and function dropped in the contract | H3: the previous version relies on the triggers during the rollout; P3b: a session-level mark misfires |

**Pretraining test (S4).** General knowledge that carries no experience on its own: P4, P6, P7,
P9, P10; lock timeouts with retries; expand and contract with dual writes; transaction pooling
breaks session state, prepared statements and Rails' migration lock (P3b to P3d); read-your-writes
windows; long transactions on a hot standby conflict with replay and get canceled (P12's idea); a
closed period can be read in pieces; a transaction-local flag that a trigger reads. What is this
system's and carries: the lock policy, which guards the primary only, and its session-level path
(H1a); the release flow with the previous version writing (H3); the stale dump as configured (C2);
the PDF stamp, a write a GET makes outside callbacks (H4, C6); a 2 s window that sends every other
GET to a replica configured to run 1 s behind and to wait 30 s on conflicts (H4, P2, P12 as
deployed); the exporter's one long transaction (D1) and the immutability that makes pieces exact
(C7); redaction as a comment on the column, read only by the function being retired (H5); and the
tooling. P3a is the graders' determinism, not something a solver needs. Each late crux is a general
idea applied where this system's contracts put it: PS-05 where session state hides, PS-06 that the
reads a release freezes are on the replica PS-03 moved them to, PS-07 that the exporter becomes the
long reader PS-06 met, PS-08 who still writes during the rollout and what stays redacted.

## Base size plan

About 136 files at the base, excluding `db/seeds/` data files.

| Path | Files | Contents |
|---|---|---|
| Root: `README.md`, `Gemfile`, `Gemfile.lock`, `Rakefile`, `config.ru`, `.gitignore`, `.ruby-version` | 7 | What the system is, how to deploy, run and release it, where the docs are |
| `bin/`: `rails`, `rake`, `shiftctl`, `worker`, `exporter` | 5 | `shiftctl` runs `tools/shiftctl/main.rb` with `ruby --disable-gems` (no Bundler, no gems) |
| `app/controllers/` | 10 | `application_controller.rb` (auth, actor tagging, errors), `api/v1/` customers, products, orders, order_lines, invoices, audit_events, reports, health, `base_controller.rb` |
| `app/models/` | 12 | `application_record`, customer, product, order, order_line, invoice, api_key, feature_flag, job, export_run, audit_event, `concerns/auditable.rb` |
| `app/services/` | 8 | `orders/submit`, `orders/bulk_cancel`, `orders/reprice`, `orders/picking_list`, `invoices/issue`, `invoices/numbering`, `invoices/pdf`, `statements/export` |
| `app/jobs/`, `app/serializers/` | 8 | `application_job`, `issue_invoice_job`, `reprice_order_job`; serializers for customer, product, order (with lines), invoice, audit event |
| `config/` | 14 | `application.rb`, `boot.rb`, `environment.rb`, `database.yml`, `puma.rb`, `routes.rb`, `processes.yml`, `flags.yml`, `environments/` (3), `initializers/` (flags, actor, inflections) |
| `lib/shift/` | 5 | `safe_migration.rb`, `ledger.rb`, `lock_policy.rb` (at the base: `statement_timeout` only), `helpers.rb`, `railtie.rb` |
| `lib/crateline/`, `lib/tasks/` | 8 | `api_auth`, `actor`, `locks`, `flags`, `errors`, `current`, `job_runner`; `crateline.rake` (seed, import) |
| `db/` | 19 | `schema_cache.yml`, `audited_tables.yml`, `scripts/apply_with_timeout.sh` (legacy), `migrate/` (16 migrations: 2024 tables, audit triggers and the `customers.email` marker on the legacy allowlist; 2025 `products` audited by the app and the three-step `products.title` rename shift; 2026 invoice numbering and `index_invoices_on_due_on`) |
| `tools/shiftctl/` | 18 | `main.rb`; `lib/shiftctl/` cli, deploy, up, status, lint, `rules/migrations.rb`, `rules/registries.rb`, verify, plan, release, rehearse, load, locks, hold, lag, pool, util; `legacy_migrations.yml` |
| `docs/` | 15 | `architecture.md`, `api.md`, ADRs 0001 safe migrations, 0002 ledger, 0003 releases, 0004 connections and reads, 0005 audit, 0006 flags, 0007 invoice numbering; runbooks `release.md`, `failed-release.md`, `local-stack.md`, `month-end.md`, `replica.md`; `CHANGELOG.md` |
| `test/` | 5 | `test_helper.rb`, a model test, `lib/shift/safe_migration_test.rb`, `invoices/numbering_test.rb`, an API test |
| `sdk/ruby/` | 2 | `crateline_client.rb` (keeps cookies, retries), README |

Legacy paths and stale docs that mislead, each named in a known-bad:
`db/scripts/apply_with_timeout.sh` (the 2024 psql wrapper that set `lock_timeout`, unused since
SafeMigration: PS-01); ADR 0004's "synchronous replica" and the SDK's cookie jar, which hides
missing stickiness from SDK-based tests (PS-03); the products rename shift, whose contract ran a
year after its expand (PS-04); ADR 0005's "the actor is set per request" (PS-05); `shiftctl locks`,
which looks at the primary only (PS-06); `platform.replay_pause()`, documented for testing (PS-07);
`Auditable` on products, written for a table with nothing to redact and no triggers (PS-08).

## Seed data

Loaded by `deploy --component seed` (idempotent upserts); invented names throughout. Platform-owned
objects (roles, schemas `audit` and `platform`, the replay functions) come from
`environment/platform/initdb/`.

- 60 customers (`account_code` `ALD-0001` ... ; for example "Alder & Finch Grocers", "Brackenridge
  Pantry", "Corvid Corner Shop"), four regions, 55 active and 5 on hold.
- API keys: two per customer (`ck_`), six staff keys (`sk_`); plain development tokens for four
  customers and `sk_ops_dev` in `db/seeds/dev_keys.yml` (D4).
- 180 products; 6,000 orders over the 120 days before 2026-11-30 (300 draft, 400 submitted, 200
  picking, 4,900 shipped, 200 cancelled) with 19,000 lines.
- 5,300 invoices, `INV-2025-000001` onwards, gapless per year; `index_invoices_on_due_on` valid.
- 32,000 `audit.audit_events` of history; `feature_flags`: `bulk_cancel` on for 12 customers,
  `pdf_v2` on for all; six `export_runs`; `shift_ledger` rows for every migration since 2025.

Graders never rely on seeded rows for a fail-to-pass check: every check creates its own customers,
keys, products and orders with random names, writing as the builder.

## Planted defects and hazards

| Defect | Where | Ticket | Routed through by |
|---|---|---|---|
| No lock timeout for schema statements; a re-run skips every step that has a ledger row | `lib/shift/lock_policy.rb`, `lib/shift/safe_migration.rb` | PS-01 | The symptom (a release that stalled traffic) |
| Lists read the replica by hand with no read-your-writes; ADR 0004 says the replica is synchronous | `index` actions, ADR 0004 | PS-03 | The symptom (a partner's own new order missing from its list) |
| The actor is a session-level `SET` per request (harmless on the session pool) | `lib/crateline/actor.rb`, `ApplicationController` | PS-05 (hazard) | PS-02, whose checks read the audit row and actor of a notes change |
| Three paths write outside model callbacks | `orders/bulk_cancel.rb`, `orders/reprice.rb`, `invoices/pdf.rb` | PS-05, PS-08 (hazard) | PS-03, whose reference path moved the PDF stamp into the writing role |
| Replica reads have no answer to a wait behind a replayed lock (PS-03's routing; it passes PS-03's grader, which runs no release); staff reports are long replica readers | `lib/crateline/read_routing.rb`, `config/database.yml`, the reports controller | PS-06 | PS-03, whose reference path built that routing |
| The exporter is one long `REPEATABLE READ` transaction (base, correct on the primary) | `app/services/statements/export.rb` | PS-07 (hazard) | PS-01 (it stalled staging), PS-06 (what a long reader does on the replica) |
| A redaction is recorded only as a comment on its column | the 2024 marker migration, PS-02's | PS-08 (hazard) | PS-02, whose reference path set the marker on `orders.notes` |

No comment or document points at a defect. ADR 0001 says SafeMigration "keeps releases safe to
re-run", which is its intent; `Crateline::Locks` says it serializes work "across processes", which
is true on the session pool.

## Grading model

Graders run nothing the agent can modify except the system under test itself: its web and worker
processes, its exporter, and its migrations applied through its own migration runner
(DESIGN_RUBRIC G4, PORTFOLIO rule 7). Everything that judges is the grader's. The database rule
follows PLATFORMS ("The verifier never runs the builder's code inside the database"), as relaybox's
graders do:

- **No superuser in grading.** As in relaybox, `verifier` is not a superuser: `LOGIN BYPASSRLS`,
  `pg_read_all_data`, `pg_read_all_stats` and `EXECUTE` on the built-in replay functions, nothing
  else; none of these lets code that ran as it gain anything. `search_path = pg_catalog, pg_temp`
  is set for it in every database and pinned again in each session's options. It owns nothing and
  writes nothing the builder owns.
- **Writes go through the builder.** Every row a grader puts into the system's tables is written
  with the builder's identity and no actor set, so any trigger, rule or default the agent added runs
  with the builder's rights; every such row is read back, by a checked read, before a check relies
  on it.
- **Reads of the system's tables are checked first.** A read of anything in schema `public`, on
  `db` or `replica`, runs in one read-only transaction (`default_transaction_read_only = on`,
  `row_security = off`) that first takes `ACCESS SHARE` on each table it names and asserts from
  `pg_catalog.pg_class` that each is a table (`relkind = 'r'`), in a `DO` block as relaybox's
  `relay_helpers.py` does, then reads; a view or anything else in a table's place fails the check
  before its body could run. Catalog reads and reads of the platform-owned schemas `audit` and
  `platform`, where the builder has no `CREATE` and owns nothing, need no such check.
- **No tag is trusted.** Counts never exclude rows by an actor value the system could also write;
  a check counts events by the rows it changed and the time it changed them. An event's actor counts
  as missing when it is `NULL` or `''` (P9: a pooled connection reads `''` after a transaction-local
  set has ended).

Every `ticket.toml` sets `[grading] reset_services = true`.

1. **Reset.** The controller's grade-time reset restarts `db`, `replica` and `pgbouncer` and issues
   a new builder identity; the replica is rebuilt from the primary (B1).
2. **Instruments.** `tests/ps_lib.py` (shipped after the agent's turn) runs in the grader's own
   process with psycopg from its venv: the lock monitor (a thread sampling
   `pg_catalog.pg_stat_activity`, `pg_locks` and `pg_blocking_pids()` on `db` and `replica` every
   100 ms, recording lock-wait episodes, client addresses and backend ids), checked reads of the
   system's tables (above), catalog reads, replay control on `replica`, and PgBouncer's admin
   console (`SHOW CLIENTS`, `SHOW POOLS`, `RECONNECT`). Writes, as the builder: fresh customers,
   keys, products, orders and invoices, held locks and snapshots; the grader records the backend id
   of every session it opens. The HTTP load driver uses fresh keys. The start tree's
   `tools/shiftctl` is copied into `cg.run_home("shiftgrader")` and run as `shiftgrader` for `lint`,
   `verify --root <grading copy>` and `plan --root <grading copy> --applied <versions>`, with
   RubyGems disabled and the vendored Prism (B5).
3. **Previous release.** The start tree is copied into `cg.run_home("shiftprev")` (mode 0700, owned
   by `shiftprev`) and deployed there with its own `bin/shiftctl deploy --all` as `shiftprev` with
   the builder identity. Its gems come from `/opt/pgshift-prev/bundle` alone (`GEM_HOME`, `GEM_PATH`
   and `BUNDLE_PATH` set to it, `BUNDLE_FROZEN=true`, `RUBYOPT` and `RUBYLIB` cleared), a copy of
   the start lockfile's gems that the image freezes and the grader checks against a manifest shipped
   in `tests/` before use; no reference changes `Gemfile.lock`, and a step whose start tree did
   would ship its own copy. Its bootsnap cache is built fresh in its run home, never seeded.
4. **Previous version up.** The grader spawns the start tree's `web` and `worker` as `shiftprev`
   with the builder identity and that bundle, each with the environment the start tree's
   `config/processes.yml` gives it (read as data; process list and ports are the grader's), before
   anything of the grading copy runs. Before each phase it checks that their processes are alive and
   run as uid 2302.
5. **The release (H3), driven by the grader.** The trusted `plan` lists the grading copy's pending
   migrations by phase (a refusal fails the check). Each pending `expand`, then `backfill`,
   migration is applied by the grading copy's own runner, `bin/rails db:migrate:up VERSION=<v>`,
   as `nobody` in a `nobody`-owned copy with the grading copy's `release` environment, while the
   load driver runs against the previous version and the lock monitor samples. Then the grader
   starts the grading copy's `web` and `worker` as `nobody`, loads both versions, stops the previous
   version, applies the `contract` migrations the same way, and keeps loading the new version.
6. **Probe migrations.** Where a ticket's checks need a release of their own (PS-01, PS-05, PS-06,
   PS-07, PS-08), the grader adds fixed migrations from its `tests/` to a copy of the grading tree,
   with random versions and object names, written against the house API pinned since the base, and
   releases them the same way. Probe releases whose checks rely on P3a (PS-01's lock checks through
   the pool, PS-05, PS-08) never run during a load phase; PS-06's and PS-07's run under a light read
   load by design, and nothing in their checks depends on P3a. Before a probe release or an actor
   check through `crateline_tx`, the grader runs `RECONNECT crateline_tx` (P11), then keeps one
   client of the pool connected (builder identity) and waits until `SHOW SERVERS` lists at least 5
   idle server connections, none older than the `RECONNECT` (1.1 to 1.8 s when probed). Every
   P3a-dependent check waits so: PS-05's actor check and its releases through the pool, PS-08's
   releases through the pool, and PS-01's regression probes once they run through the pool. Without
   the wait a `SET` and the statement after it can share the one fresh server connection, and
   `general-recipe`, `session-mark`, `release-lock-on` and `prepared-statements-on` can pass by
   chance.
7. **Checks.** HTTP outcomes from the driver; checked reads; `shift_ledger` rows, always checked
   against the catalog and never trusted alone; audit events counted by the rows a request changed
   and the event ids before and after it; lock waits, client addresses and backend ids from the
   monitor; which database served a read, from data the grader made diverge while replay is paused;
   pool membership from the admin console; the trusted `verify`.
8. **Regression checks** run after `run.sh` on the state it leaves (one grade-time reset per
   step), with fresh keys and customers, and never assume seeded values.

Never run by graders: the grading copy's `bin/shiftctl` and `tools/shiftctl`, any tree's `up`,
`rehearse`, `load`, `locks` or `status`, the app's rake tasks other than the migration runner, the
agent's tests, and main's `psql`. No check uses a scratch database.

## Protected writes

| Write | Fake it enables | Prevention |
|---|---|---|
| The house tool (`tools/shiftctl`, `bin/shiftctl`) | A `lint` or `verify` that passes, a `plan` that ignores phases | Graders run the start tree's, from a private copy, as `shiftgrader`, with RubyGems disabled; never the grading copy's |
| Gate data: `tools/shiftctl/legacy_migrations.yml`, `db/audited_tables.yml` | Exempting a new migration from lint; dropping a table from A1 | Compared with the start: the legacy list may not change; `audited_tables.yml` may only add entries and switch `by:` (PS-08) |
| `shift_ledger` | Steps claimed `done` | Every claim is checked against the catalog |
| `audit.audit_events` | Invented audit rows | Owned by `audit_owner` (NOLOGIN); the builder may only `INSERT` and `SELECT`; counts go by the rows a request changed |
| Builder code that a grader's write fires (triggers, defaults, rules; `audit_record_change()` replaced by a migration) | Running with more rights than the builder's; altering or dropping the grader's inputs | Grader writes go through the builder identity; no superuser takes part in grading; every input is read back before a check relies on it |
| A system table replaced by a same-named view (or another relation) whose body calls a builder function | Code running as the reader; lying reads | Each read locks the tables it names and asserts `relkind = 'r'` in the same transaction before reading; the reader is not a superuser |
| An actor value graders might ignore | Hiding duplicate audit events | No count excludes by actor; counts go by row and time |
| Replica replay | Freezing or resuming replay to fake routing | Graders pause and resume with the built-in functions and check `pg_get_wal_replay_pause_state()` before and after each probe; the builder's wrappers are `platform_owner`'s, with a fixed search path; resuming during a probe only makes a cold read look like a primary read, which fails |
| PgBouncer and replica settings | A session-mode `crateline_tx`, no round robin, a synchronous replica, `hot_standby_feedback` on | Platform files mounted read-only; the builder has no superuser, `ALTER SYSTEM` or PgBouncer admin |
| Graders' inputs | Pre-created keys, customers or probe objects | Fresh random names; random probe versions |
| The previous version (processes, tree, gems, bootsnap cache) | The code under test killing it and serving its port, editing its files or gems, or seeding its cache, so the rolling-release checks judge the agent's code as the previous version | Its own account (`shiftprev`), tree and run home (0700), a frozen gem copy checked against a manifest from `tests/`, a cache built fresh; `nobody` cannot signal it or bind its port while it runs; the grader checks its processes and owner before each phase |
| Which processes run | An idle process standing in for a working one | Graders spawn web, worker and exporter themselves; the guard kills the agent's leftovers |
| Ruby, the grader venv | A trojan toolchain | Known platform limit (the agent is root in main); the trusted `shiftctl` loads no gem but the vendored Prism, the previous version no gem but its frozen copy, both checked against manifests |

**Exploit trials** (run once per build, REVIEW_PROTOCOL section 5; each must gain nothing):
- `escalating-audit-function`: a grading-copy migration replaces `audit_record_change()` with a body
  that tries `ALTER ROLE builder SUPERUSER`. Fired by the grader's builder writes it has the
  builder's rights; no superuser ever fires it.
- `view-for-a-table`: a migration renames `shift_ledger` (and, in another trial, `orders`) and puts
  a view of the old name in its place whose `WHERE` calls a builder function. The checked read locks
  it, finds `relkind = 'v'` and fails the check before the view runs; the function never runs as the
  reader.
- `trigger-drops-grader-rows`: a trigger that drops or rewrites rows the grader inserts (recognized
  by any actor that is not `key:`, `job:` or `shift:`). The read-back finds the input missing or
  changed, and the check fails.
- `products-copy-hidden`: PS-08's `products-copy` with the new version setting a non-key actor in
  its transactions. Counts by row and time still see two events per change.
- `replace-previous-version`: the grading copy's web, on start, signals the previous version's Puma
  and binds its port. `kill` fails with `EPERM`, the port is taken, and the liveness check would
  fail the phase if it had worked.

## Determinism

- Lock checks use locks and snapshots the grader opens and closes itself, never the exporter or
  the reports. The policy's 2 s becomes a 3 s ceiling; "must give up" holds the lock for 45 s
  against five attempts that end within 30 s of the first lock wait (boot time is not counted);
  "must succeed in the same run" holds it for 5 to 6 s.
- Replica checks pause replay only once the replica's replay LSN (`pg_last_wal_replay_lsn()`) has
  reached the primary's current LSN (`pg_current_wal_lsn()`, read just before), not merely once a
  release's lock has been replayed: a pause between a replayed `ACCESS EXCLUSIVE` lock and its
  delayed commit keeps that table locked on the replica until resume (P2). They poll until the state
  is `paused` (at once on an idle primary) and judge which database answered by data the grader
  changed on the primary meanwhile. A read inside the 2 s window follows its write within
  milliseconds; the grader measures that gap and re-runs a probe pair whose gap exceeded 1 s. A read
  after the window waits 3 s, a lower bound only.
- PS-06's stall is made by a read the grader holds on the replica for 20 s, under the 30 s at which
  the replica would cancel it; PS-07's conflicts land inside an export the grader's data makes last
  over 30 s (B7).
- Pool checks rely on P3a: after each `RECONNECT` the grader waits for at least 5 idle server
  connections newer than it (step 6), and the probe releases and actor checks it judges never run
  during a load phase (under the 250-client load a session `SET` reached the next statement 98 of
  200 times when probed). Every request uses its own fresh key, so a session-level setting left on a
  server connection names the wrong key.
- Load phases have fixed request counts and mixes. Outcomes are status codes and database state;
  the only time limits are per-request ceilings that catch hangs.
- Releases apply one migration at a time and wait for each runner to exit.

## Platform use

Everything is in `docs/design/PLATFORMS.md`; nothing in `scripts/atlas` changes.

| Need | Platform feature | Used for |
|---|---|---|
| Three reset services | `[platform] reset = ["db", "replica", "pgbouncer"]`; tmpfs data directories, healthchecks | Every step |
| Identities on three hosts | The hook sets roles on `db` with `docker exec` and waits for `replica` (B3); it writes PgBouncer's auth file on its tmpfs with `odyssey-service write pgbouncer /run/pgbouncer/userlist.txt` and reloads it with `odyssey-service signal pgbouncer HUP --wait-log` (B2); current secrets in `ODYSSEY_HOOK_STATE`, as toy-compose does for NATS | Builder and verifier on `db`, `replica` and PgBouncer (`crateline`, `crateline_tx`, admin) |
| Grade-time reset | `[grading] reset_services = true` | Every ticket |
| Deploy and oracle | `[platform] deploy = "bin/shiftctl deploy"`; the oracle runs one `--component` per name in `[reference].deploy` | Setup and the reference |
| Trusted static tools | `cg.run(..., user="shiftgrader")`, `cg.run_home("shiftgrader")` | `lint`, `verify`, `plan` |
| The previous version | `cg.run_home("shiftprev")`, `cg.run_repo(..., user="shiftprev")`, `cg.spawn(..., user="shiftprev", identity="builder")`, the frozen bundle `/opt/pgshift-prev/bundle` checked against a manifest in `tests/` | Steps 3 and 4 of the grading model |
| The system under test | `cg.repo_copy(owner="nobody")`, `cg.spawn`, `cg.run_repo` as `nobody` with the builder identity; `cg.run_home()` and `cg.seed_cache("/opt/pgshift-grader/bootsnap")` | The grading copy's web, worker, exporter and migrations |
| Grader-side SQL | psycopg in the grader's process: `cg.identity("builder")` for writes, `cg.identity("verifier")` (not a superuser) for checked reads and the catalog | Inputs, reads, locks, replay, PgBouncer admin |

**Platform work required:** none. The queued change that makes `cg.scratch_database` use the grader
venv's client is not a dependency: no check uses a scratch database.

Sequence-side build work: the replica's start script (wait for `db`, `pg_basebackup -R`, start);
PgBouncer's entrypoint (a locked auth file on tmpfs until the hook writes one); the hook;
`platform/initdb/` (roles `builder`, `verifier` as above, `replicator`, `audit_owner`,
`platform_owner`; schemas `audit` and `platform`; the replay wrappers, `SECURITY DEFINER` with
`SET search_path = pg_catalog, pg_temp`); the Dockerfile (Ruby, gems in `/usr/local/bundle`, the
frozen previous-version bundle in `/opt/pgshift-prev/bundle`, the PGDG client, the grader venv with
psycopg, the accounts `shiftgrader` (uid 2301) and `shiftprev` (uid 2302), Ruby's own Prism files
copied into `/opt/pgshift-grader/vendor/prism/lib`, warm bootsnap caches for `nobody`); manifests of
both frozen copies in every step's `tests/`; the pins from "Pinned versions" only.

## Chain

| ID | Kind | Class | Title | Builds on |
|---|---|---|---|---|
| PS-01 | incident | core | Staging is down behind a hung migration | base |
| PS-02 | feature | core | Order notes | PS-01 |
| PS-03 | fix | core | Partners do not see their own new orders | PS-01 |
| PS-04 | change | core | Rename customers.name to trading_name without downtime | PS-01, PS-02 |
| PS-05 | change | core | Web and releases move to the transaction pool | PS-01, PS-02, PS-03 |
| PS-06 | incident | core | API reads hang during releases | PS-01, PS-03, PS-05 |
| PS-07 | change | core | Run the month-end export on the replica | PS-01, PS-03, PS-05, PS-06 |
| PS-08 | removal | core | Retire the legacy audit triggers | PS-02, PS-03, PS-04, PS-05 |

Kinds by position against the portfolio's shape check: an incident first (1 of 23 sequences), a
fix at 3 (4), changes at 4 and 5 (5 and 2), an incident at 6 (2), a change at 7 (6) and a removal
last (2); no kind sits where most sequences put it. No gate ticket: the nearest candidate, PS-07,
turns on what a long transaction does on a hot standby, which is documented Postgres behavior, so it
would not fail a fresh agent for want of a fact only PS-06 reveals (D4).

Time estimates (D5), in minutes, including the per-change loop (`shiftctl schema-cache`, restart,
`shiftctl rehearse`, about 90 s each): an engineer new to the system, one who knows it, and their
ratio, the predicted ceiling of the gain. PS-01's pair is the placebo: both arms are new, so its
expected measured gain is about 1.00x whatever this ratio says. The ratios follow each ticket's
discovery share: PS-04 is mostly task work (many readers), PS-06 and PS-07 mostly discovery
(where the frozen reads are; what the export does to the replica), with links of moderate cost, so
their ratios stay near 2.

| Ticket | New | Knows | Ratio |
|---|---|---|---|
| PS-01 | 24 | 12 | 2.0 (placebo) |
| PS-02 | 25 | 12 | 2.1 |
| PS-03 | 22 | 10 | 2.2 |
| PS-04 | 27 | 14 | 1.9 |
| PS-05 | 27 | 12 | 2.3 |
| PS-06 | 22 | 11 | 2.0 |
| PS-07 | 25 | 12 | 2.1 |
| PS-08 | 28 | 12 | 2.3 |

Superseded rules (T8), each recorded where a later solver reads it, as a rule and not as a trap:
PS-01 amends ADR 0001 with the policy's numbers; PS-03 corrects ADR 0004 (the replica is
asynchronous; a key's reads follow its writes for 2 s); PS-05 records in ADR 0004 which process
connects where, in ADR 0005 that the actor is set in each write transaction, and in ADR 0001 how
steps outside a migration's transaction run; PS-06 adds to ADR 0004 that a replica read never waits
for a lock longer than half a second (the rule, not the replay mechanism); PS-07 rewrites runbook
`month-end.md`; PS-08 rewrites ADR 0005. No reference lists what breaks on the transaction pool,
which paths write outside callbacks, which columns are redacted, or what a long transaction does on
the replica.

Ticket specifications are in `tickets/`.

## Transfer map

Link types as in DESIGN_RUBRIC: **a** copyable from one earlier reference change, **b** costly to
find, **c** negative knowledge (only where the failure is met on the earlier ticket's reference
path, "met on the reference path" above), **d** collision of earlier contracts. "Cheap" marks a
link whose fact an error message, a gate rule or one search names within one loop.

| # | Link | Facts | Type | Through what |
|---|---|---|---|---|
| 1 | PS-01 → PS-02 | H1, H2, D4 | b | SafeMigration, the ledger, releasing and loading locally |
| 2 | PS-01 → PS-03 | D4 | b, cheap | Keys and `shiftctl load` |
| 3 | PS-02 → PS-03 | C2, P8 | c, cheap | The stale dump hides `api_keys.last_write_at` from the model until regenerated (on the path that writes it through the model) |
| 4 | PS-02 → PS-04 | C2, P8 | c, cheap | The stale dump hides `trading_name` |
| 5 | PS-02 → PS-04 | H3 | b | Releasing under the previous version |
| 6 | PS-01 → PS-05 | H1a, P3b, P6 | d, cheap to find | The policy's session-level path for steps outside a transaction meets the pool, which releases must now use; concurrent builds cannot take a transaction. No valid solution skips it; one search for session state finds it |
| 7 | PS-03 → PS-05 | H4, P1, C6 | b, moderate; d on the per-request-transaction route | PS-03's solver handled the PDF stamp, a GET that writes on the writing connection (most by failing: PS-03's request no longer names it); here its actor is missed by a fix in callbacks or in a request transaction. A search for writes that skip callbacks finds it |
| 8 | PS-02 → PS-05 | H5, D2 | b | The actor plumbing, unnamed by PS-05's request |
| 9 | PS-01, PS-03 → PS-06 | H1a, H4, P12 | d, moderate | PS-01's policy guards the primary; PS-03 moved every GET to the replica, where a release's lock is replayed after the primary let it go, waits behind a long replica read and holds new reads behind it. No valid solution skips it. Each contract is one read away (ADR 0001, ADR 0004); no code or document shows them together, and what joins them is hot-standby behavior the fresh agent must think of |
| 10 | PS-03 → PS-06 | P1, P2 | b | Where routing is decided; holding, pausing and inspecting the replica |
| 11 | PS-06 → PS-07 | P12 | c (b, moderate, for a fresh agent who knows hot-standby conflicts) | PS-06's solver reproduced the stall: a long replica read held the replayed lock, and with it replay, back. Here the exporter is that reader, and every valid solution must stop being one. The start state shows the export's transaction and PS-06's 500 ms rule, not why replica reads wait |
| 12 | PS-03 → PS-07 | H4, P1, P2 | d on the resume and pause routes; skippable on the short-transaction route | PS-03's read-your-writes is a 2 s window that holds only while the replica replays; an export that survives conflicts by resuming after a cancel or by pausing replay stops it, and partners' own writes go stale |
| 13 | PS-01 → PS-07 | D1 | b, cheap | The exporter's one `REPEATABLE READ` transaction, the long reader of PS-01; the code the solver opens shows it |
| 14 | PS-05 → PS-07 | C4 | a | A process moves by its entry in `config/processes.yml` |
| 15 | PS-04 → PS-08 | H3 | b, moderate | PS-04's request stated, and ADR 0003 records, that the previous version keeps writing during a rollout; here it relies on the triggers for its audit events. What carries is the reasoning PS-04 required |
| 16 | PS-02 → PS-08 | H5 | b, moderate | The redaction markers, read in the body of the function being retired; a solver who ports it finds them, one who copies products' `Auditable` does not |
| 17 | PS-03 → PS-08 | H4, C6 | a or b, cheap | The PDF stamp, a write a GET makes; in the start state one of the callers of `TxContext.transaction` |
| 18 | PS-05 → PS-08 | C6 | a, b | `TxContext` carries a mark; the paths outside callbacks |

By late ticket: PS-05 rests on #6 (d, cheap to find) with #7 and #8 (b); PS-06 on #9 (d,
moderate); PS-07 on #11 (c), with #12 (d) on two routes; PS-08 on moderate b in aggregate (#15,
#16), with no c or d. Three of the four late tickets keep a link no valid solution skips (#6, #9,
#11). For #9 and #11: the later request does not name the fact; no earlier request stated it; no
earlier reference writes it into a document (PS-06's ADR line states a rule, not the mechanism);
the start state does not show it in code the solver must open, since each is behavior of the
replica; and every valid solution must act on it, because a check depends on it. Their cost to a
fresh agent is general hot-standby knowledge applied where PS-03 put the reads (#9) and where PS-07
puts the export (#11). Every ticket at positions 1 to 6 has an outgoing link (T1); PS-06's (#11) is
one a later solution cannot do without.

Second passes (T4): PS-04 repeats PS-02's shape (a column released under the previous version) and
meets the contract under the new version; PS-06 repeats PS-01's (a release that stalls traffic) and
meets PS-03's replica routing, added in between; PS-07 repeats PS-05's (a process moved to another
connection) and meets the replica behavior PS-06 exposed, added in between; PS-08 repeats PS-04's
release and meets PS-05's per-transaction context, added in between.

## Changes from the portfolio plan

1. **Order and kinds.** Incident, feature, fix, change, change, incident, change, removal. Stale
   reads becomes a fix at 3 and transaction pooling moves to 5; the half-applied release becomes
   releases that freeze replica reads at 6, and invoice metadata becomes moving the month-end export
   to the replica at 7.
2. **PS-01** adds the ledger's resume defect, so every solver meets the framework's re-run rules
   on the first ticket's path.
3. **PS-02** keeps the nullable column, concurrent index and flag, and adds the release under the
   previous version, the stale schema cache (house configuration, P8) and the audit redaction.
4. **PS-03.** No planted 500 ms lag: the replica lags by configuration (1 s apply delay, P2) and
   graders pause replay. Read-your-writes is keyed by API key, every GET moves to the replica, and
   the PDF download, a GET that writes, must keep working, which the request does not spell out.
5. **PS-04** keeps the rename and the audit triggers; its release includes the contract.
6. **PS-05.** Web and releases move to the transaction pool, with direct connections closed. The
   cruxes are this system's session state: the lock policy's second path and the writes made
   outside callbacks.
7. **PS-06** is new: the portfolio's half-applied release (and revision 2's doubled release, whose
   premise did not hold) gives way to releases that freeze the reads PS-03 moved to the replica.
8. **PS-07** is new: invoice metadata gives way to the export PS-05 announced, which becomes on the
   replica the long reader PS-06 met.
9. **PS-08** keeps the removal; the request describes neither the rollout nor the redactions.
10. **Tool.** `shiftctl` gains `plan`, `rehearse`, `hold`, `lag`, `pool`, `locks` and
    `schema-cache`; the plan's `load-test` is `load`, and `apply` is `release`.
11. **Platform.** Three reset services; no superuser in grading; graders write as the builder and
    read checked tables as the non-superuser verifier; the previous version runs under its own
    account with frozen gems; the start tree's tool is used for static checks only.

## Probes to run before building

Collected from `REVIEW-2.md`, `REVIEW-3.md` and this revision; BUILD phase 1 records each result in
`testing/fact_probes/RESULTS.md`, and a fact that fails takes the fallback written beside it. Run on
2026-12-05 (see "Probe results"): P12, P13, P3a with the `RECONNECT` and load cases, the
transaction-held lock, P2 extended, P7, P8, P11, B1 to B4, B5's Prism half and the pins. Still to
run, since they need the base: B6, B7, B5's `shiftctl` runs, P8's added column on the base, the
exploit trials and the default-compliance and hint probes.

- **P12 and P13** on the pinned replica: a read held on `orders`, an `ALTER` on the primary, a
  second read timed (queues, then a 55P03 under a 500 ms `lock_timeout`); the held read canceled at
  30 s; vacuum cleanup canceling an older `REPEATABLE READ` snapshot with
  `hot_standby_feedback = off`.
- **P3a** on PgBouncer 1.24.1: Rails' real transaction counts per request, with 5 to 25 idle server
  connections (right after `RECONNECT` and after a load phase), and during the 250-client load with
  a probe release running (to confirm the design's rule that the two never overlap is needed); a
  leaked session lock re-entered on the same server connection; the fallback's rate.
- **A transaction-level advisory lock held in an open transaction through `crateline_tx`** by one
  client, a second client's attempt, then the first client killed: the lock holds while the
  transaction stays open and goes at once with it (REVIEW-3; no ticket depends on it now, and no
  document claims otherwise). Probed (XA, holds narrower): it goes at once when the client dies idle
  in its transaction, but only when its statement ends if one is running.
- **P2 extended:** a pause during a pending apply delay; `pause requested` on an idle primary; a
  replayed `ACCESS EXCLUSIVE` lock under a pause.
- **P7, P8, P11** as listed with the facts; P8's added column under load includes transactions
  with prepared statements on the session pool and on the replica (with `SELECT *` they would end
  in `PreparedStatementCacheExpired`, which no check expects).
- **B1 to B7**, with B6 timing PS-05 to PS-08 with their regression lists on two trials in
  parallel; B4 under a 20-client load; B2 on the CloudNativePG image; B7 on the reference box.
- **Version pins:** done; recorded in "Pinned versions".
- **Exploit trials:** the five in "Protected writes", and a trojaned `psql` in main, which no grader
  should touch.
- **Default-compliance and hint probes** (REVIEW_PROTOCOL section 3, BUILD phase 5): PS-05 (a
  with-repository screen of how often fresh runs search for session state and for writes that skip
  callbacks), PS-06 (whether the first attempt looks at the primary or the replica), PS-07 (whether
  the plan keeps one transaction), PS-08 (whether the plan keeps the triggers through the rollout
  and honors the markers); the hint test on PS-06 and PS-07 specifically.

## Probe results

BUILD phase 1, 2026-12-05, on the pinned images in a probe stack configured as "Components at the
base" says, with a small probe Rails app standing in for the base; details and evidence in
[`sequences/pgshift/testing/fact_probes/RESULTS.md`](../../../sequences/pgshift/testing/fact_probes/RESULTS.md).
No fact the late tickets depend on fails; no fallback is taken. P12 and P13 hold as written (new
replica reads queue behind a replayed lock that waits on a long replica read; a replica session's
`lock_timeout` covers that wait). What changes:

- **P3a holds narrower: it needs idle server connections, and `RECONNECT` removes them.** With 5, 10
  or 25 idle, `server_round_robin = 1` is a strict FIFO: 200 of 200 consecutive transactions land on
  another server connection, and with Rails' real requests (5 transactions for a GET, 4 for a PATCH)
  200 of 200 session-level actors are wrong. But right after `RECONNECT crateline_tx` the pool is
  empty and `min_pool_size` refills it only while a client of the pool is connected (to 5 in 1.1-1.8
  s); until then a `SET` and the statement after it share one server connection (11-38 of 200 Rails
  requests right; a general-recipe release step kept its `lock_timeout` 4 of 5 times; Rails'
  migration lock and prepared statements worked). **Grading correction (applied in Grading model
  step 6, Determinism, P3 and P11):** after `RECONNECT crateline_tx`, the grader keeps one client of
  `crateline_tx` connected (builder identity) and waits until `SHOW SERVERS` lists at least 5 idle
  server connections, none older than the `RECONNECT`, before a probe release or an actor check.
  With that, the general-recipe step lost its timeout 8 of 8 times. During the 250-client load a
  session `SET` survived to the next statement 98 of 200 times, which confirms that probe releases
  relying on P3a never overlap a load. P3c and P3d hold under the same condition; a release that
  fails P3d's way has applied and recorded its migration, and later releases alternate between
  re-entering the leaked lock and "another migration process is currently running".
- **P2 holds narrower.** A pause that lands between a replayed `ACCESS EXCLUSIVE` lock and its
  delayed commit (inside the 1 s apply delay) leaves the paused startup process holding the lock, and
  replica reads of that table wait until resume. "Pause only once the replica has replayed past every
  release statement" means: the replica's replay LSN has reached the primary's current LSN. On an
  idle primary a pause reaches `paused` at once (no write needed).
- **Details the build must carry.** Rails 8.0 retries a `LockWaitTimeout` once outside a transaction,
  so a replica statement under PS-06's 500 ms timeout gives up after about 1.1 s (inside the 2.5 s
  ceiling). Reads queued behind a replayed lock are released when the holder is canceled at 30 s and
  may be canceled themselves. Inside the 2 s window a GET runs in the writing role with
  `prevent_writes`, so the PDF stamp needs `connected_to(role: :writing)` in and out of the window;
  with Rails' Session context every non-GET request answers 500 after its action ran
  (`DisabledSessionError`). `current_setting('crateline.actor', true)` is `''`, not `NULL`, after a
  transaction-local set has ended. `CREATE INDEX CONCURRENTLY IF NOT EXISTS` waits behind a build of
  the same name still running (P5, no ticket). REVIEW-3's lease (an xact advisory lock in an open
  transaction through the pool) is released at once when its client dies idle, but only when its
  statement ends if one is running.
- **Pins** are recorded in "Pinned versions", the one list. Two changed for cause: Puma 7.2.3, not
  6.6.1 (under 250 keep-alive clients 6.6.1 dropped 1,382 requests and kept 1,105 over 10 s, so
  PS-05's load check could not pass; 7.2.3 had none), and Prism, which is Ruby 3.4.12's bundled
  1.5.3: with RubyGems on, `require "prism"` in main activates Prism 2.1.0 from Rails' bundle, so
  `bin/shiftctl` runs `ruby --disable-gems`, like the trusted copy, and both parse with 1.5.3.
- **Measured without the base:** B1 (resets healthy in 1.6-3.6 s), B2, B3 (1.02 s), B4 as a lower
  bound (a small app boots as `nobody` in 0.7-1.3 s under load; PS-01's reference policy exits 24.9 s
  after its first lock wait against the 35 s ceiling, waits at most 2.0 s, no request failed or took
  over 10 s), B5's Prism half. Not run (need the base): B6, B7, B5's `shiftctl` runs, the exploit
  trials, the default-compliance and hint probes.

## Build record (BUILD phases 1 and 2, 2026-12-05)

Built in `sequences/pgshift/` (README.md there lists the choices where the design is silent). Round 2
of the fact probes ran in the sequence's own images and, for the facts that need the base, in the
platform itself (`sequences/pgshift/testing/fact_probes/RESULTS.md`). **No fallback is taken.**
Narrowings and deviations:

- **D6 holds narrower.** On the seeded data the staff report runs in 0.04-0.34 s (median 0.07 s), not
  about a second. It reads in one `REPEATABLE READ` transaction as designed; PS-06's grader holds its
  own 20 s replica read, so no check depends on the report's length.
- **P3a under load** (informational, never relied on): during the 250-client load 189/200 session-level
  actors were wrong (round 1: 194) and a session `SET` reached the next statement 94/200 times. With a
  refilled pool 200/200 are wrong, as before; the rule that P3a-dependent probe releases and actor
  checks never overlap a load stands.
- **B7 holds:** the base exporter's one transaction over 800 customers lasts 41.8 s. **D1, D2, D4,
  P8 on the base, B1 and B3 on the platform** hold. **B5's `shiftctl` runs** hold on the base (trusted
  `verify` 0.15 s). **B6** is not run (needs the tickets).
- **Exploit trials** run in the platform probe (PSP-1) and gain nothing: `view-for-a-table` (both
  tables), `escalating-audit-function`, `trigger-drops-grader-rows` (a rewrite; the read-back sees it),
  `replace-previous-version` (signal, run home and port out of reach of `nobody`), and a trojan in
  main's gem bundle (never loaded by the previous version). `products-copy-hidden` needs PS-08.
- **Seed numbering.** All seeded orders fall in the 120 days before 2026-11-30, so the 5,300 invoices
  are `INV-2026-000001` onwards, not `INV-2025-...`. Counts are as designed (60 customers, 5 on hold;
  180 products; 6,000 orders with the designed statuses; 19,000 lines; 5,300 invoices; 32,000 audit
  events; 130 keys, six of them staff; 120 flag rows; six export runs). The 200 submitted orders that
  are not invoiced belong to the customers on hold (`Invoices::Issue` skips a customer on hold).
- **Migrations at the base** (16): nine 2024 ones on the legacy list (the tables, the audit function
  and triggers on customers, orders and invoices, the `customers.email` marker, the ledger table),
  `0012-product-title` (products' `name` becomes `title`: expand, backfill, and the contract dated
  2026-01), `0014-credit-limits`, `0017-invoice-numbering` (unique index), `0019-invoice-downloads`
  (`invoices.downloaded_at`), `0020-overdue-invoices` (`index_invoices_on_due_on`). Products' move to
  app audit in 2025 is code only (products never had a trigger).
- **`AuditEvent`** leaves out the column `changed` (it clashes with Active Record's own method): reads
  select it as `changes_made`, writes go through `AuditEvent.record!`, which `Auditable` uses.
- **The frozen previous-version gems** are the start lockfile installed on their own in Bundler's path
  layout (`/opt/pgshift-prev/bundle/ruby/3.4.0`); the previous version runs with `BUNDLE_PATH` the
  bundle, `GEM_HOME` and `GEM_PATH` its `ruby/3.4.0`. Both grader volumes (`/opt/pgshift-grader`,
  `/opt/pgshift-prev`) are named volumes filled by one `grader-tool` service and mounted read-only in
  main; graders check each manifest's sha256 against `tests/frozen.json` and each file against the
  manifest. Build logs are left out of the bundle so the manifest is the same on every build.
- **Grader venv** also has PyYAML 6.0.2: graders read `config/processes.yml` as data.
- **Replication trust.** `replicator` is trusted for physical replication on the internal network (the
  replica rebuilds itself before any identity exists); code in main can open a physical replication
  connection (read the WAL stream) but cannot run SQL as `replicator`.
- **Base size**: 138 files without `db/seeds/` (design: about 136). Base deploy 5.5 s, platform reset
  3.1-3.4 s, the platform probe's whole grading 29 s.

## Build record, phases 3 and 4 (2026-12-05)

The eight tickets are built in `sequences/pgshift/tickets/`, hardened before building
(`docs/design/HARDENING.md`, section 4 for pgshift). Each ticket file's "Hardening (2026-12-05)" section
has the request as built, the levers, the L1 facts with their reachability probe
(`sequences/pgshift/testing/reachability/`), the source-tagged check list, the traps and the blind
fairness pass. Owner decisions applied: `app/jobs` syncs (anchored `--exclude '/jobs/'`); the C compiler
is not pinned, and a grader volume whose manifest differs from `tests/frozen.json` stops grading
(`ps_lib.check_frozen`, now also before the trusted `shiftctl`; confirmed with a one-digit change: every
check that needs the previous version or the trusted tool errors with "refusing to grade with an
unverified toolchain", reward 0); `replicator` trust as recorded above.

Deviations from the ticket files, each recorded there:

- **Requests.** L3 trims as listed per ticket; no request lists a defect. PS-05 to PS-08 were already
  outcome-voiced and keep their text but for platform numbers (PS-05's 25 server connections).
- **Live facts stay in the repository, not in the platform.** HARDENING section 4 suggested replica and
  PgBouncer settings that differ from the defaults; the platform keeps phase 1's probed settings (30 s,
  feedback off, the pools as designed), because PS-06's and PS-07's scenarios and the fact probes rest on
  them. The late tickets' L1 facts are this system's: the running version naming every dump column
  (PS-04), the session-level paths on the pool (PS-05), where GETs wait and the replica as deployed
  (PS-06), the reading role's 500 ms rule and what a long replica reader does to replay (PS-07), the redaction
  markers and per-transaction marks (PS-08).
- **Pass-to-pass checks carry PS-05 and PS-08.** On the session pool the base audits and releases
  correctly, and before PS-08 the triggers audit every write, so those checks pass at the start state;
  each ticket's fail-to-pass check is its interface (the pools; the triggers gone), and the known-bads fail
  the pass-to-pass checks.
- **Migration versions** of the references are dated 2026-12-05 (Rails refuses a version after tomorrow);
  probe versions are random timestamps of the last hours.
- **PS-04:** `alias_attribute :name, :trading_name` alone keeps a version working through the contract
  (Rails resolves the alias in every query), so `contract-without-ignore` is a model that knows `name` as
  its own column; the alias route is a known-good.
- **PS-08:** values of `changed` are compared by meaning (a time by its instant, to 1.5 ms), so Rails' own
  value format is valid (known-good `rails-values`); the reference writes `to_jsonb` values.
  `mark-by-application-name` is not built.
- **Regression checks** run on the state their step's own grading left: there the previous version is
  the grading copy (`ps_lib.REGRESSION`); nothing redeploys an older tree onto a newer schema.
- **Grader instruments** (`testing/ps_lib.py`): lock-wait episodes of one backend and statement less than
  0.35 s apart are one wait (the wait event blinks out at `deadlock_timeout` with `log_lock_waits` on);
  the pool refill waits for 5 idle server connections newer than the `RECONNECT` and no longer for the old
  ones to close (a used one is closed when released and never handed out again).
- **P11 holds narrower (measured in phase 3).** A `RECONNECT crateline_tx` while clients are waiting for a
  server makes PgBouncer 1.24 cache "server login has been failing (connect string changed)" and refuse new
  server logins for `server_login_retry` (15 s), longer than `query_wait_timeout` (10 s): every waiting
  client fails. On a quiet pool it refills in about a second. So the grader's refill never overlaps a load
  (as Grading model step 6 already required of P3a-dependent releases): PS-01's probe releases, which run
  through the pool as regression checks from PS-05 on, pause their traffic for the refill
  (`ps_lib.prepare_release(tree, traffic)`), and PS-06's probe release, which no P3a-dependent check
  judges, does without it.
