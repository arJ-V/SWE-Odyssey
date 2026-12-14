# ADR 0001: Safe migrations

Status: accepted, January 2025

## Context

In 2024 schema changes were SQL files applied by hand, and twice a change locked a busy table during
the day. Rails migrations alone do not stop a migration from doing that, and nothing told us which
changes could ship while the previous version of the app was still serving.

## Decision

Every migration since 2025 inherits `Shift::SafeMigration` (`lib/shift/safe_migration.rb`) and
declares the shift it belongs to (`shift "NNNN-slug"`, one id per piece of work, shared by its
migrations) and its phase:

- `expand`: adds what the new version needs (columns, tables, indexes, triggers); the previous
  version keeps working.
- `backfill`: changes data only.
- `contract`: removes what no running version uses any more.

SafeMigration runs a migration as numbered steps, one per schema statement or helper call, records
each step in the shift ledger (ADR 0002) and runs each under the house's lock policy
(`lib/shift/lock_policy.rb`). This is what keeps releases safe to re-run. Steps of a migration with
`disable_ddl_transaction!` run one by one on the release connection; all other migrations run in
one transaction.

Helpers (`lib/shift/helpers.rb`): `add_index_concurrently`, `sync_columns` and `drop_sync` (two
columns kept equal while both exist, for renames), `backfill_in_batches`, `create_audit_trigger` and
`redact_in_audit` (ADR 0005).

## The gate

`bin/shiftctl lint` reads every migration (never loads it) and fails on:

| Rule | What |
|---|---|
| S1-base | the migration does not inherit `Shift::SafeMigration` |
| S2-declare | no shift or no phase |
| S3-index | an index on an existing table built without `algorithm: :concurrently` (or the helper) |
| S4-ddl-transaction | a concurrent index in a migration that runs in a transaction |
| S5-rename | `rename_column` or `rename_table`: the running version would lose the name |
| S6-phase | removals outside `contract`, data changes outside `backfill`, schema changes in `backfill` |
| S7-rewrite | changes that rewrite the table (a volatile default, a type change) |

The 2024 migrations are listed in `tools/shiftctl/legacy_migrations.yml` and skipped.
