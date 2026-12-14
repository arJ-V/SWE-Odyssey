# Crateline

Crateline is the ordering system of a food wholesaler. Independent grocery stores (our customers)
order through a JSON API with their API keys; the warehouse picks and ships; finance invoices and sends
month-end statements. It is a Rails 8.0 API-only application on a Postgres 17 primary with a streaming
read replica, behind PgBouncer.

| Where | What |
|---|---|
| `app/` | Controllers (`api/v1`, the staff console's `api/v1/staff`), models, services (orders, invoices, statements, credit, warehouse), jobs, serializers |
| `lib/shift/` | The migration framework every migration since 2025 uses (ADR 0001, 0002) |
| `lib/crateline/` | API keys, the audit actor, feature flags, locks, errors, the job runner |
| `config/processes.yml` | Each process and the environment it runs with (ADR 0004) |
| `db/migrate/` | Migrations; `db/schema_cache.yml` is the schema dump releases ship (ADR 0003) |
| `db/audited_tables.yml` | Which tables are audited, and how (ADR 0005) |
| `tools/shiftctl/`, `bin/shiftctl` | The house tool |
| `docs/` | `architecture.md`, `api.md`, `adr/`, `runbooks/`, `CHANGELOG.md` |
| `sdk/ruby/` | The Ruby client some partners use |

## Running it locally

The local stack (runbook `docs/runbooks/local-stack.md`) has the primary (`db`), the replica
(`replica`) and PgBouncer (`pgbouncer`); `psql` reaches PgBouncer as the `builder` role with no
arguments.

```
bin/shiftctl deploy --all        # pending migrations, the development keys, feature flag rows
bin/shiftctl up                  # web (two Puma processes, :3000 and :3001) and the worker
curl -s -H 'Authorization: Bearer sk_ops_dev' localhost:3000/api/v1/orders?per=2
bin/shiftctl load --seconds 20   # HTTP load with the development keys
bin/shiftctl down
```

## shiftctl

`bin/shiftctl` is plain Ruby run with RubyGems off: it never boots Rails and reads migrations as data.

| Command | What |
|---|---|
| `deploy --all`, `--component schema\|seed\|flags` | Brings the local database to the tree's state |
| `dev seed`, `test [--setup]` | An empty database's reference data; the test database |
| `up`, `down`, `status` | Processes, the shift ledger, pending migrations |
| `lint`, `verify` | The gates: migration rules, and the registries (flags, audited tables) |
| `plan`, `release`, `rehearse` | A release of the working tree: its order, applying it, and a rehearsal under load with both versions on a copy of production |
| `schema-cache --from-migrations` | Regenerates `db/schema_cache.yml` from a database built by the migrations |
| `load`, `locks`, `hold`, `lag`, `pool` | Load, lock waits, holding locks and snapshots, the replica's replay, PgBouncer |

Every change passes `bin/shiftctl verify`. Releases follow ADR 0003 and the runbook
`docs/runbooks/release.md`.

## Tests

`bin/shiftctl test` runs the tests against `crateline_test`, a database built from the migrations alone
(`bin/shiftctl test --setup` creates it); each test rolls back.
