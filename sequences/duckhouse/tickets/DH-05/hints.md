- Tallybird re-identifies what it corrects. When it corrects an invoice that a credit note applies to, it
  issues the credit note again under a new `credit_note_id`, with `orig_ref` holding the old note's id
  and the old note's `issued_at`, and it never voids the old note in the feed. Only the newer note counts.
- A voided credit note comes again with `voided_at` set; `1900-01-01 00:00:00` there means "not voided".
  Amounts are positive and reduce revenue.
- Tallybird's times are Dublin wall-clock time; our months are UTC months.
- Credit notes reach revenue only through the legacy rollup today, and the board reads it too.
- The close: whatever changes in a closed month shows up as an adjustment in the first open month.
- A note can be re-issued twice (its invoice corrected twice): the second replacement's `orig_ref` names the
  first replacement. A note counts only when no later note names it in `orig_ref` (and it is not voided).
- Credit notes belong to the UTC month they were issued in (docs/metrics/definitions.md).
- Production's warehouse holds `legacy.legacy_revenue_rollup` as a table. dbt never drops the relation of a
  model whose files are deleted, so it stays in production unless a release step drops it (`releases/`, an
  `op: drop` step, numbered above the highest step the ledger holds: `bin/dh releases`; 0012 is taken).
- The rollup has two more readers: the board pack export (`exports/board_pack.yml`, section
  `revenue_by_account`, with its exposure in `models/marts/exports/_exports__exposures.yml`) and receivables'
  credits (through `int_revenue__credits`). An export reads a mart or a metric (ADR 0013); dbt does not parse
  export specs, so `rg legacy_revenue_rollup` finds what the manifest does not.
