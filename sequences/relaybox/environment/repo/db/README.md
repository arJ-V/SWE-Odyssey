# db

The database of relaybox: Postgres, schema `relay` (owned by the deploying identity). Business
time is the platform clock in schema `platform` (`platform.sim_clock`, moved only with
`platform.clock_advance`), which the platform owns; see ADR 0007.

## Migrations

`db/migrations/NNNN_<name>.sql`, applied in order, each once, by `relayctl deploy --component schema`
(or `relayctl migrate`), and recorded in `schema_migrations`.

- A migration runs in one transaction, unless its first line is `-- relay:no-transaction`; then
  each statement runs on its own.
- A migration changes the schema only. Backfills, repairs and any other change to rows are steps
  of the ops ledger (`deploy/ops`, ADR 0009); the one exception is `delivery_transitions`, which is
  part of the schema: the delivery state guard reads it.
- A released migration is never edited. `db/migrations.sum` holds the checksum of each; add the
  checksum of a new one with `relayctl migrate sum`. `relayctl migrate new <name>` makes the next
  file; `relayctl migrate status` shows what this database has applied.
- Deploy never drops a table.

`relayctl verify` (C4-migrations, C9-ops) checks the names, numbers and checksums, and that no
migration writes rows.

An index on a table that grows with traffic (`deliveries`, `events`, `dispatch_log`,
`delivery_attempts`, `audit_log`, `idempotency_keys`) is built `CONCURRENTLY`, in a migration that
starts with `-- relay:no-transaction`; a plain `CREATE INDEX` locks the table against writes while it
builds (docs/postmortems/2025-12-02-migration-lock.md).

### History

0001-0010 are the baseline, squashed in 2025-12 from the migrations of the first year: the tables of
the core (tenants, endpoints, subscriptions, events, outbox, deliveries, breakers, idempotency,
dispatch control, the ops ledger, the bridge). After them, one migration per change:

| Migration | Change |
|---|---|
| 0011 | API key details and key usage (ADR 0011) |
| 0012 | tenant contacts (ADR 0011) |
| 0013 | history imports (ADR 0017) |
| 0014 | replay jobs (ADR 0016) |
| 0015 | metering (ADR 0012) |
| 0016 | audit export (ADR 0013) |
| 0017 | the portal's test sends; the message log's index (ADR 0019) |
| 0018 | the index housekeeping finds expired idempotency rows with |

## Seeds

`db/seed/*.sql`: reference data the code owns (retry tiers, singleton rows), loaded by `relayctl
deploy --component seed` on every system in file name order. `singletons.sql` holds the rows of the work
that runs under a lease (ADR 0010). Seeds are idempotent upserts:
loading them twice changes nothing. Customer data (tenants, keys, endpoints, subscriptions) is not
seeded; it lives on each system. `db/seed/dev/`: a development tenant and its endpoints, loaded
only by `relayctl dev seed` (`*.sql`, and `*endpoints.yaml`, whose secrets are sealed in Go).

## Registries

- `internal_tables.yaml`: the tables whose writes need no outbox row (ADR 0001).
- `sealed.yaml`: the columns that hold sealed values (ADR 0008).
