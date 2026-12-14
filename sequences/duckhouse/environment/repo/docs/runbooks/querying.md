# Runbook: querying

```
bin/dh sql "select * from marts.mart_exec__kpi_board order by month"
bin/dh sql "describe marts.fct_product_events"
bin/dh sql --limit 1000 "select ..."
```

`dh sql` opens the warehouse read-only, so it works while nothing is building (DuckDB allows one
writer; a build holds the file). Schemas are the layers: `staging`, `intermediate`, `marts` (core and
marts), `metrics`, `legacy`, `reference` (seeds), `audit` (failing tests' rows), `ops` (runs and the
release ledger, written by `dh`).

Over the raw files, without building:

```
bin/dh sql --drops "select dt, count(*) from read_csv('tallybird/invoices/*/*.csv', all_varchar=true, hive_partitioning=true) group by 1 order by 1"
bin/dh sql --drops "select * from read_parquet('siskin/events/dt=2026-10-21/*.parquet') limit 20"
bin/dh sql --drops "select json from read_ndjson_objects('rookbook/accounts/dt=2026-10-31/accounts.jsonl') limit 5"
```

Relative paths resolve against `DH_DROPS_ROOT` and `DH_CLOSE_ROOT`. All times in the warehouse are UTC
(the session's TimeZone is UTC).
