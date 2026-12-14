# db

The Postgres schema of streamyard: every table lives in schema `sy` (`pkg/pg` sets the search
path), in one database per environment (`sy_sbx_N` for a sandbox, ADR 0006).

```
db/migrations/NNNN_<what>.sql   the schema, in order (ADR 0005)
db/migrations.sum               sha256 of every migration (bin/streamctl db sum)
db/seed/reference.sql           reference data, upserted by deploy's seed component
db/seed/dev.sql                 development rows for a sandbox (bin/streamctl dev seed)
```

## Migrations

- **Schema only.** A migration creates or alters tables, indexes and constraints. Rows are written
  by consumers, by ops steps and by the seed, never by a migration (ADR 0005, gate `C3-ledger`).
- **Numbered without gaps**, applied in order by `bin/streamctl deploy --component migrate`, each
  once, after the pending `phase: pre` ledger steps. The next number is the highest file's plus
  one.
- **Never edited once applied.** `db/migrations.sum` records each file's checksum; deploy refuses
  an applied migration whose file changed, and the gate (`C4-migrations`) and
  `internal/deploy`'s `TestTheRepositorysMigrationsMatchTheirSum` refuse a sum that is stale.
  After adding a migration, run `bin/streamctl db sum`.
- **An upgrade, not a fresh start.** A migration runs on the previous release's database, with its
  rows. A migration the existing rows could fail needs them put right first, by a `phase: pre`
  ledger step (ADR 0005, point 3).
- **Indexes for what is read.** A resource of the read API or a report that reads a table by a
  column gets an index on it in the same release (see `0025`-`0028`).

## Tables

| Table | Written by | Read by |
|---|---|---|
| `currencies`, `reason_codes` | seed | sinks (validation), API, export |
| `stores`, `warehouses`, `fulfilment_channels`, `store_devices` | ledger steps | `pkg/stores` at start, API |
| `orders`, `order_lines` | sy-orders, sy-kiosk-json | API, finance export |
| `refunds` | sy-refunds | API, finance export |
| `payments` | sy-payments | API |
| `store_daily_totals` | sy-daily | API, finance export |
| `dead_letters` | sy-audit | API, `dlq stats` |
| `finance_export_runs` | sy-finance-export | API, `finance-status` |
| `sink_offsets` | transactional sinks (`consume.RunTx`) | the runner, `lag`, `groups report` |
| `ops_applied`, `service_state` | deploy (the ledger) | deploy, `ops list`, `up`, `status` |
| `replay_audit` | `streamctl replay` | people |
| `topic_owners` | deploy's topics component (the topics it creates) | deploy's topics component |

Conventions for tables (and columns) we add:

- **Money** is `bigint` minor units with a `char(3)` currency referencing `currencies`, or the
  store's currency (ADR 0007). Never a float, never a numeric.
- **Times** are `timestamptz` (instants); a store-local day is a `date` (ADR 0004).
- **Natural keys.** A sink's table is keyed by the id its records carry, so landing a record
  again changes nothing (ADR 0002, point 5).
- **Where a row came from.** Tables landed from a topic keep `landed_at` and, where useful, the
  record's position (`orders.src_partition`, `src_offset`), so a row can be traced to its record.

## Trying a migration

- In tests: the integration tests (`-tags integration`, ADR 0019) build a fresh schema from
  `db/migrations` in order for each test, so a new migration is exercised by every one of them.
- In a sandbox: `bin/streamctl sandbox create`, then `bin/streamctl deploy --component migrate` in
  its shell, against a copy of production's database (ADR 0006).

## Seeds

`db/seed/reference.sql` is idempotent (`ON CONFLICT ... DO UPDATE`) and runs on every deploy: a
reference row changes there. `db/seed/dev.sql` adds a development store and warehouse and their
rows to a sandbox, for `dev/fixtures/` (dev/fixtures/README.md); it is never loaded into a deployed
environment.
