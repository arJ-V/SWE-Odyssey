- Feature SQL here reads the `known_orders`, `known_refunds`, `known_sessions` and `known_support`
  relations, which hold only the events of batches that had landed before the cutoff (`$as_of`); it
  never reads the staging views directly. Batches can land days after their events, and a batch can be
  delivered twice.
- Windows are half-open: `event_time >= $as_of - INTERVAL 30 DAY AND event_time < $as_of`. The gate
  rejects BETWEEN.
- A feature is a registry entry plus one SQL file per version, which must return exactly
  `(entity_id VARCHAR, value BIGINT)` for a money feature. DuckDB's sum of BIGINT is a HUGEINT, so cast
  it.
- A version gets runs and is served only once it is published: status `published` in its registry
  entry, and `bin/featctl publish <name>@1`, which locks its hash and slot.
- A consumer's rules may only name refs declared for that consumer in the registry.
- Money is integer minor units everywhere: 300.00 is 30000.
- A cancellation is a separate `order_cancelled` event repeating the order's `order_id` and
  `amount_minor`; the `order_placed` event stays. A refund is a `refund_issued` event, for part or all
  of an order, and can come after the order's window.
- `bin/featctl deploy --component offline --component online` computes the runs and loads the online
  store; `bin/featctl parity-check` compares what the SDK serves with the latest run.
- The sandbox's clock is `FEATURELY_NOW` (2026-03-02T06:00:00Z).
- Each batch version has its own lag in its registry entry (when its run is served from, after the cutoff); the customer features use 30m.
