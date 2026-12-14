- The numeric codec (`modules/core`, `NumericCodec`) parses through a double and truncates to the
  column's scale, so about half of all amounts are a cent low; the schema map gives unconstrained
  numeric DOUBLE. Both break ADR 0002 ("exact representation").
- Existing rows are repaired by a `resync` warehouse ops step (ADR 0008), numbered after the highest
  applied step (0023: `cdcctl ops list`); a migration must not write rows.
- `raw.invoices` ids 1-2412, `raw.invoice_lines` 1-7930 and `raw.payments` 1-2377 were imported
  before the bridge from the old billing system: they are not in `shop`, have no `_cdc_lsn` or
  `_cdc_op`, and must stay exactly as they are (finance's 2023 revenue comes only from them).
