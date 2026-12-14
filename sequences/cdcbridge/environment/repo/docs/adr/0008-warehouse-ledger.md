# ADR 0008: The warehouse ledger

Status: accepted (2024-01), amended 2026-09 (pruning 0001-0031)

## Decision

- **Migrations** (`warehouse/migrations/NNNN_name.sql`) change schema only: create tables, add
  columns, create views. They never write rows and never drop or rename a table or column
  (`G4-migrations`). Recorded in `meta.schema_migrations`.
- **Ops steps** (`warehouse/ops/NNNN_name.yaml`) change rows, through a registered op kind that
  uses the applier (ADR 0002). Recorded in `meta.ops_applied`.
- Numbers are never reused. Steps applied everywhere are pruned from the tree (migrations
  0001-0031 are in `warehouse/schema/baseline.sql`; ops 0001-0023 only in production's ledger), so
  deploy refuses a number at or below the highest applied one.
- Deploy runs migrations before ops steps (`cdcctl deploy`, components in order).

## Op kinds

| Kind | Parameters | Does |
|---|---|---|
| `resync` | `tables` (or `table`), optional `where` | re-reads rows from the source by key through the applier, stamped with the snapshot's position |
| `bootstrap` | `tables` (or `table`) | initial load of tables whose `raw` table is empty |

`cdcctl ops list` prints the kinds the build knows.
