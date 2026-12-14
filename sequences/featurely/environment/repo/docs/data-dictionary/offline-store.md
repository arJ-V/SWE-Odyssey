# The offline store

DuckDB at `$FEATURELY_HOME/offline.duckdb` (ADR 0002). Schemas: `raw` (the landing area as
ingested), `stg` (staging views), `snap` (run tables), `meta` (the store's records), and
`backfill_v0` in older copies. Open it with `bin/featctl query "SQL"` or, in code,
`featurely.offline.db.connect(cfg, read_only=True)`; both set the session zone to UTC.

All `TIMESTAMP` columns are naive and hold UTC. Convert epoch milliseconds with `epoch_ms(...)`,
never `to_timestamp(...)`, whose result follows the session zone.

## `raw.batches`

One row per batch, written by ingest at the batch's first landing (`featurely/offline/ingest.py`).

| Column | Type | Meaning |
|---|---|---|
| `source` | VARCHAR | `orders`, `refunds`, `sessions`, `support` or `accounts` |
| `batch_id` | VARCHAR | The manifest line's `batch_id` |
| `seq` | BIGINT | The manifest line's `seq` |
| `landed_at` | TIMESTAMP | The first landing's `landed_at` |
| `events` | BIGINT | The manifest line's `events`: what the producer said it sent |

Primary key `(source, batch_id)`. Ingest takes the batches that have landed by the house clock and
that it has not ingested, in manifest order, one transaction per source.

## `raw.events`

One row per event of an ingested batch, every source in one table. Columns are the event fields the
store uses ([sources.md](sources.md)); a field a source does not have is NULL.

| Column | Type | From |
|---|---|---|
| `source` | VARCHAR NOT NULL | the batch's source |
| `batch_id` | VARCHAR NOT NULL | the batch file's name |
| `event_id` | VARCHAR NOT NULL | `event_id` |
| `type` | VARCHAR NOT NULL | `type` |
| `customer_id` | VARCHAR | `customer_id` |
| `zone_id` | VARCHAR | `zone_id` (orders) |
| `order_id` | VARCHAR | `order_id` (orders, refunds) |
| `time_ms` | BIGINT NOT NULL | `time_ms`, epoch ms |
| `order_time_ms` | BIGINT | `order_time_ms` (order cancellations) |
| `amount_minor` | BIGINT | `amount_minor` (orders, refunds) |
| `reason` | VARCHAR | `reason` (order cancellations, refunds, accounts changes) |
| `platform` | VARCHAR | `platform` (sessions) |
| `topic` | VARCHAR | `topic` (support) |

Fields not listed are not kept: `items`, `refund_id`, `session_id`, `ticket_id`. The accounts
source's `owner_id` goes to `raw.account_owners`.

## `raw.account_owners`

The owner each accounts change names (ADR 0012), by batch and event.

| Column | Type | Meaning |
|---|---|---|
| `batch_id` | VARCHAR | The accounts batch |
| `event_id` | VARCHAR | The change's `event_id` |
| `owner_id` | VARCHAR | The owner whose plan the change names |

## Staging views (`stg.*`)

Views over `raw.events` joined to `raw.batches`, one per source, without internal test accounts
(`featurely/offline/staging.sql`). Each has the batch's `batch_id` and `landed_at`, so a reader can
say what was known when.

| View | Columns |
|---|---|
| `stg.orders` | `event_id`, `type`, `order_id`, `customer_id`, `zone_id`, `event_time`, `order_time` (when the order was placed, for both types), `amount_minor`, `batch_id`, `landed_at` |
| `stg.refunds` | `event_id`, `order_id`, `customer_id`, `event_time`, `amount_minor`, `reason`, `batch_id`, `landed_at` |
| `stg.sessions` | `event_id`, `customer_id`, `event_time`, `platform`, `batch_id`, `landed_at` |
| `stg.support` | `event_id`, `customer_id`, `event_time`, `topic`, `batch_id`, `landed_at` |
| `stg.accounts` | `event_id`, `type`, `customer_id` (the member profile), `owner_id`, `event_time`, `reason`, `batch_id`, `landed_at` |

`event_time` is the event's `time_ms` as a `TIMESTAMP`. Test accounts are dropped by id pattern
(`^c_99[0-9]{4}(:|$)`, `registry/entities.yaml`); `stg.accounts` also drops changes that name a test
account as the owner.

## `known_orders`, `known_refunds`, `known_sessions`, `known_support`

Temporary views, made per connection by `featurely/offline/known.py` before each evaluation of a
feature at a cutoff: the staging view's rows with `landed_at < $as_of`. Same columns as the staging
view. Feature SQL reads these and nothing else (H1-known-at). They do not exist in a connection that
did not make them; to look at what was known at a moment by hand:

```sql
SELECT count(*) FROM stg.orders WHERE landed_at < TIMESTAMP '2026-01-07 00:00:00'
```

## Run tables (`snap.<name>__v<k>`)

One table per batch version with runs, made by the offline materializer
(`featurely/offline/runs.py`).

| Column | Type | Meaning |
|---|---|---|
| `entity_id` | VARCHAR NOT NULL | The entity |
| `as_of` | TIMESTAMP NOT NULL | The run's cutoff, 00:00Z of a UTC day |
| `value` | the dtype's SQL type | The feature's value for the entity at that cutoff |

A run is the rows of one `as_of`. Runs are sparse: an entity with no activity in the window has no
row. A run is recomputed whole (its rows replaced in one transaction) when the
version's definition changes. Run tables of retired versions stay until someone drops them; the
registry no longer names them.

## `meta.runs`

One row per run (ADR 0002).

| Column | Type | Meaning |
|---|---|---|
| `ref` | VARCHAR | The version, `<name>@<k>` |
| `as_of` | TIMESTAMP | The run's cutoff |
| `computed_at` | TIMESTAMP | The house clock when the run was computed |
| `definition_sha` | VARCHAR | The definition hash featctl gave for the version when it was computed |
| `rows` | BIGINT | Rows in the run |
| `served_from` | TIMESTAMP | `as_of` + the version's `lag` (its registry entry) |
| `served_until` | TIMESTAMP | `as_of` + the version's `ttl`; NULL for a version without one |

Primary key `(ref, as_of)`. Which run is in force at a moment is ADR 0002's serving rule over these
rows (`featurely.offline.runs.in_force`).

Useful queries:

```sql
-- the last three runs of a version
SELECT as_of, computed_at, rows, served_from FROM meta.runs
WHERE ref = 'customer_sessions_30d@1' ORDER BY as_of DESC LIMIT 3;

-- runs computed under another definition than the version's current one
SELECT ref, count(*) FROM meta.runs GROUP BY ref, definition_sha ORDER BY ref;
```

## `meta.datasets`

One row per saved dataset (ADR 0010, `featurely/datasets/store.py`). Rows are only ever added.

| Column | Type | Meaning |
|---|---|---|
| `name` | VARCHAR, primary key | `<model>_<purpose>` by convention |
| `saved_at` | TIMESTAMP | The house clock when it was saved |
| `owner` | VARCHAR | The team that saved it |
| `note` | VARCHAR | Why |
| `labels_path` | VARCHAR | The label file, relative to `$FEATURELY_HOME` |
| `labels_sha256` | VARCHAR | The label file's bytes when the set was saved |
| `refs` | VARCHAR | The feature versions, in column order, as a JSON list |
| `rule` | VARCHAR | The builder rule it was built under (`featurely/training/rules.py`) |
| `pins` | VARCHAR | What that rule read from the store, as a JSON object (per rule) |
| `format` | VARCHAR | `parquet` or `csv` |
| `rows` | BIGINT | Label rows |
| `content_sha256` | VARCHAR | `content_hash()` of the rows: over the rows, not the file's bytes |

The set itself is `train/<name>.<format>` ([artifacts.md](artifacts.md#training-sets-train)).

## `backfill_v0.<name>`

Tables of the pre-registry backfill (`tools/backfill_v0.py`, 2024): `(entity_id, day, value DOUBLE)`.
Some old notebooks read them. Nothing in the store does, and their values do not follow ADR 0002's
"known at" rule: do not train on them.
