# ADR 0005: price_cache is derived data

**Status:** accepted

**Decision.** `price_cache` holds nothing that cannot be recomputed from `prices` (and
`products`) with the rules in `docs/pricing-precedence.md`. It exists so that reads are one
`GetItem`. It is correct when, for every SKU and region, it holds exactly what
`common/pricing.py` computes from the source rows, and it has no other source of truth.

**Writers.** Only `mf-projector` writes the cache: from the `prices` stream as rows change, and
from `feedctl cache rebuild`, which invokes the projector with `{"op": "rebuild"}` to recompute
it from the tables. `mf-dataops` writes it once, when it seeds an empty account. Nothing else
may: `feedctl verify` (rule `H5-cache-writers`) checks role policies and code, and operators have
no write access to the table (`adr/0009-protected-data.md`).

**The stream.** DynamoDB delivers the changes of one row in order, in batches. If the consumer
fails on a batch, the same batch is delivered again from its first record, so a consumer sees
some records more than once. Changes to different rows of one SKU are separate sequences.

**Consequences.**
- A reader never computes a price; it reads the cache. A writer never writes the cache; it writes
  a price row.
- When the cache is suspected to be wrong, `feedctl show-price <sku>` shows the rows, what the
  rules say and what the cache serves, side by side (`docs/runbooks/cache.md`).
