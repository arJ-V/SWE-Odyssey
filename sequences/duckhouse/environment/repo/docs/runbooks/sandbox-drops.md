# Runbook: rehearsing on a sandbox copy of the drops

The drops and the close are read-only. To see what a late file, a correction, a re-export or a new
close would do, rehearse on a copy:

```
bin/dh drops mirror --to .sandbox/late-invoice
# edit or add files under .sandbox/late-invoice/drops/... and .sandbox/late-invoice/finance-close/...
DH_DROPS_ROOT=$PWD/.sandbox/late-invoice/drops \
DH_CLOSE_ROOT=$PWD/.sandbox/late-invoice/finance-close \
DH_WAREHOUSE=$PWD/.sandbox/late-invoice/warehouse.duckdb \
    bin/dh build
DH_WAREHOUSE=$PWD/.sandbox/late-invoice/warehouse.duckdb bin/dh sql "select ..."
```

Files keep the vendor's layout: `<vendor>/<feed>/dt=YYYY-MM-DD/<batch>`. `.sandbox/` is git-ignored.
