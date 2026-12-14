# duckhouse

The analytics warehouse: a dbt project on DuckDB that reads the files our vendors drop and builds
finance, product, support, sales and executive marts on a small metric layer.

| Vendor | What | Feed format |
|---|---|---|
| Tallybird | billing: customers, invoices, invoice lines | CSV |
| Rookbook | the CRM: accounts | JSON lines, daily export |
| Siskin | product analytics: events | Parquet |
| Plover | support desk: tickets and ticket events | CSV |
| Finance | the month-end close: calendar and signed numbers | CSV and Parquet |

Start with `docs/architecture.md`; the house rules are in `docs/adr/`, the conventions in
`docs/conventions.md`, how to operate things in `docs/runbooks/`.

## Tools

Both are Python and need no install step; they use the warehouse's toolchain in `/opt/dh-venv` (dbt-core,
dbt-duckdb, duckdb and the house linter).

```
bin/dh deploy --all                      production's warehouse (copied, if warehouse/ has none), seeds,
                                         release steps and the models, exports
bin/dh deploy --component releases       one component (seeds, releases, warehouse, exports)
bin/dh build [dbt args]                  dbt build (e.g. --select +mart_finance__revenue_monthly),
                                         then one FAIL line per failing house test
bin/dh nightly                           the nightly run, as the scheduler runs it
bin/dh backfill [--from DAY] [--dry-run] re-derive an incremental fact over the landing window
bin/dh status                            last runs, facts, the landing window, pending release steps
bin/dh runs [--failed]                   every run production recorded
bin/dh releases                          the release ledger and the steps still to apply
bin/dh diff A.duckdb B.duckdb marts.x    rows one warehouse has that the other has not
bin/dh sql "select ..."                  read-only query on the warehouse
bin/dh sql --drops "select ..."          query the drop and close roots directly
bin/dh drops ls tallybird/invoices       the files a vendor dropped
bin/dh drops head siskin/events --dt 2026-10-21
bin/dh drops mirror --to .sandbox/x      an editable copy of the drops and the close
bin/dh dev-warehouse                     a warehouse built from nothing, for development
bin/dh test [--unit] [--model M]         the project's tests, chosen by what you change (dh test --help)
bin/dh lineage M [--down] [--column C]   what a model reads and everything that reads it, exports included
bin/dh explain M | exports/X.yml         one page on a model, source, exposure or export
bin/dh freshness                         have the feeds arrived, has the warehouse caught up
bin/dh audit [NAME]                      the failing rows the tests stored in the audit schema
bin/ducklint check                       the house rules (docs/ducklint.md)
```

`bin/ducklint check` and `bin/dh build` must pass before anything ships; ship with `bin/dh deploy`.
Changes to rows production already holds ship as release steps (`releases/`, ADR 0008).

## Environment

| Variable | Default | What |
|---|---|---|
| `DH_DROPS_ROOT` | `/srv/drops` | the vendors' drops (read-only) |
| `DH_CLOSE_ROOT` | `/srv/finance-close` | finance's close (read-only) |
| `DH_WAREHOUSE` | `warehouse/duckhouse.duckdb` | the warehouse file (a copy of production's) |
| `DH_PROD_WAREHOUSE` | `/srv/warehouse-prod/duckhouse.duckdb` | production's warehouse (read-only) |
| `DH_WORK` | `.dh/` | dbt's target directory and logs |
| `DH_LAKE_ROOT` | `.lake/` | where exports are written |

The warehouse, `.dh/`, `.lake/` and `.sandbox/` are git-ignored. `rm -rf warehouse && bin/dh deploy --all`
starts again from production's warehouse.
