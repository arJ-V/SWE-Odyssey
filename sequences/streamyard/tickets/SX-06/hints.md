- `inventory.state` is the stock service's compacted topic (`managed: false`, read through a reader
  schema of ours): keys `<stock code>:<sku>`, a null value withdraws the SKU, and the topic keeps
  tombstones. v2 of `inventory.state-value` added `reserved` (default 0). The house builds tables
  from compacted topics with `consume.Bootstrap`.
- Stock codes are reused: W03 was Dublin's (DUB1) until 2026-10-01, when Rotterdam (RTM1) took it
  and Dublin was reissued under W11 (ledger step 0026, `streamctl ops list`). 277 Dublin levels
  counted before then still sit under `W03:` keys and were never withdrawn there; Dublin's lines
  are under `W11:` since (61 of those SKUs have been withdrawn at Dublin since). `warehouses` holds
  only the current mapping. Mapping by it alone gives Rotterdam 1,689 lines.
- 340 lines at MAN1 and LEJ2 were last counted in August or September and are current: slow movers.
