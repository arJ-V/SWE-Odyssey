# cdcbridge

Change data capture from Fernbrook Supply's storefront database (`shop`, Postgres 16) into the data
team's DuckDB warehouse. One long-running bridge streams logical replication (pgoutput) from slot
`cdcbridge_main`, applies changes to `raw.*` (current state) and `hist.*` (every change), and
confirms positions to the source after each warehouse commit. Around it: bootstrap and resync,
parity checks, marts, exports, data-quality rules, and a legacy nightly dump.

Start with `docs/architecture.md`, then the ADRs (`docs/adr/`) and the runbooks (`docs/runbooks/`).

```
cdcctl status                 # slot, positions, tables, skipped relations, schema drift
cdcctl deploy --all           # bring the source and the warehouse to this tree (runbook release.md)
cdcctl sync-once              # stream until caught up, commit, confirm, exit
cdcctl run | stop             # the bridge, in the background
cdcctl wh query "select ..."  # the warehouse (read-only)
cdcctl source describe app.invoices
cdcctl verify-parity --table invoices
cdcctl verify                 # the house gate, then the marts against an empty schema
cdcctl source health          # slots, publication against tables.yaml, replica identities
cdcctl wh tables | ops diff | meta show applied_batches   # read-only inspection (ADR 0022)
cdcctl marts consumers raw.invoices   # who reads a relation: marts, exports, dq rules
cdcctl lag --history | metrics | policy lint
cdcctl --help
```

`bin/cdcctl` (also `cdcctl` on PATH) builds the CLI with Gradle when the sources changed, then runs
it. Kotlin 2.1 on JDK 21, Gradle 8.12 offline (`gradle :apply:test`, `gradle test`).

Connection settings come from the identity in `/shared/agent/credentials.env` (cdcctl reads it;
`psql` uses `PGPASSFILE`).
