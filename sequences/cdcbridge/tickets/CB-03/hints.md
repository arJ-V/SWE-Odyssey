- Publication `cdc_main` publishes `insert, update` only: no delete ever reaches the bridge until a
  `set_publish` source op adds `delete`.
- Rows the shop deleted while deletes were unpublished are still live in `raw`: 61 invoices (and
  their lines), 23 payments, 9 refunds, 212 contracts and 340 addresses (`verify-parity` lists them
  as rows not at the source).
- `raw.invoices` ids 1-2412, `raw.invoice_lines` 1-7930 and `raw.payments` 1-2377 are also not at
  the source: they were imported before the bridge and never came from the stream (`_cdc_op` and
  `_cdc_lsn` are NULL). A reconcile must leave them alone: only rows the bridge has written.
- `_cdc_deleted_at` is the source's commit time of the delete (not the bridge's clock), and hard
  deletes need a tombstone so a replayed older insert cannot bring a row back.
- Marts that read `raw` count deleted rows until they filter `_cdc_deleted_at IS NULL`: the base
  finance and legal marts and the newer ones (`cash_flow_daily`, `invoice_aging_detail`,
  `payment_failures`, `vat_return`, `customer_lifetime`, `contract_renewals`,
  `contract_events_daily`). `ar_aging` and `invoice_aging_detail` must change together: the dq rule
  `ar_aging_matches_detail` compares them. `cdcctl marts consumers raw.invoices` lists the readers.
