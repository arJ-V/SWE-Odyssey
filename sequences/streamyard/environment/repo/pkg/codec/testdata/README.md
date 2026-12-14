# codec test contracts

Schemas the codec's tests decode with. They are not registered anywhere and are not contracts of
any topic: `pricing/` is a small price-change contract written to exercise Avro schema resolution
(`reader.avsc` is the reader a consumer would generate; `v1`-`v3` are writer versions).

| File | What it changes against v1 |
|---|---|
| `pricing/v1.avsc` | the first writer |
| `pricing/v2.avsc` | adds an optional `note` and a `tags` array, lists the `reason` symbols in another order, and adds a `previous_minor` union: the reader skips what it lacks |
| `pricing/v3.avsc` | `price_minor` becomes a string: no reader of v1 or v2 resolves it |
| `pricing/reader.avsc` | v1 plus `channel` with a default, so a v1 writer resolves with the default filled in |
| `shapes.avsc` | every Avro type the strict walk (`strict.go`) handles, for its tests |
