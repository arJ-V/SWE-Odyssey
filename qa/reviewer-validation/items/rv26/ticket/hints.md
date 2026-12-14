What a teammate who knows this system would tell you before you start:

- The cache is derived: for every SKU and region it must hold exactly what the shared pricing
  rules compute from `prices`, `promotions` and the product's category. The projector does not
  do that today. It takes the amount from each change record as it arrives and only checks that
  the record is not older than what the cache holds, so the same row's earlier image, delivered
  again, wins over its later image.
- The `prices` stream delivers a row's changes in order, but a batch on which the function
  failed is delivered again from its first record. That is the retry mechanism to rely on: if a
  cache write fails, let the invocation fail. The projector catches the error, logs
  `cache_write_failed` and moves on, which is how a SKU stays stale for good.
- The client factory pins the SDK's retry budget very low (one retry). The fault drills show
  what that means: `feedctl drill start --throttle 0.3 --table price_cache` throttles write
  attempts, `--stuck "<sku>|us"` makes one cache item unwritable until the drill is stopped. In
  legacy retry mode DynamoDB's backoff starts at 50 ms and doubles.
- Cache writes already go through one function in the projector that compares with the current
  item, writes on the condition that the item's `version` is unchanged, and publishes
  `PriceChanged` when the served amount changed. A rebuild that goes through it, only for the
  items that differ, publishes exactly the corrections; the rebuild as it is writes every item
  it computes straight to the table.
- A scan returns at most 1 MB per page; `prices` and `products` are both larger. The rebuild as
  it is reads one page of each.
- Operators cannot write `price_cache`; verify and rebuild run in the projector and the CLI
  invokes it. After changing shared code, `deploy.py --all` publishes the layer and rolls every
  function to it.
