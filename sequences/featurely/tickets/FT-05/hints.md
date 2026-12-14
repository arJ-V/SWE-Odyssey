- A streaming version is a registry entry (mode `streaming`, window in whole UTC days, `stream: {inputs,
  aggregation}`), one handler per version that uses only the handler API, and a lock entry
  (`bin/featctl publish`). The zone feature is a working example: a cancellation counts against the UTC
  day its order was placed, and test accounts are skipped.
- The SDK's streaming read sums one UTC day of counters, knows only the `sum` aggregation, and turns
  every missing streaming value into 0 whatever the version's policy.
- Training sets and parity-check know only runs: the builder refuses streaming versions and
  parity-check skips them, because they have no offline definition. A streaming value must be what was
  known at the label's moment itself, not at a cutoff.
- A streaming version's parity population is the entities with counters in its view (the parity ADR).
- Deploy's `stream` component builds the counters of a new streaming version from the landing area.
- A consumer's rules may only name refs declared for it; views are declared in the registry, and the
  key encoder has golden vectors there too.
- On production's data the new versions' rebuild cannot read every batch from the landing area: the
  refunds service's bucket deletes batch files five days after they land, so the files of refunds
  batches landed before 2026-02-25T06:00Z are gone while their manifest lines stay. The consumer meets them
  first: no version read refunds before, so it reads that source from its beginning; it may not open
  the offline store, so it records such a batch as applied and moves on. Deploy's rebuild
  must replay such a batch from the offline store's copy (`raw.events` by `batch_id`, ingested at its
  first landing; deploy's `stream` component runs after `offline`, and a rebuild may open the offline
  store read-only), through the same handler, each event once. Skipping those batches leaves 24-25
  February's refunds out of the window. `bin/featctl landing show <refunds batch of 20 February>`
  errors; `bin/featctl query "SELECT count(*) FROM raw.batches WHERE source = 'refunds'"` shows them.
