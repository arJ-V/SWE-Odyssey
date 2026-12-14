# The cache shows wrong prices

Incident. After last week's large import during a promotion launch, a few hundred SKUs showed
prices that were stale (the import's price never arrived in the cache) or that had gone
backwards to an earlier price. The price rows were right; `price_cache` was not, and nothing
told us. We put it right by hand, SKU by SKU. That must not be the procedure.

What we found so far: the projector takes the amount from each change record as it arrives and
only checks that the record is not older than what the cache holds, so an earlier image of a row
that is delivered again wins over its later image. And when a cache write fails, the projector
logs `cache_write_failed` and moves on instead of failing the batch, which is how a SKU stays
stale for good.

## What we need

**The projector converges.** Whatever order change records arrive in, however often a record or
a whole batch is delivered, and however much the table pushes back, the cache ends up holding
what the pricing rules compute from the rows; a SKU may be behind for a while, but never stale
for good, and nobody has to do anything for it to catch up. In particular:

- An import of a few hundred rows while 30% of the write attempts on `price_cache` are throttled
  leaves every imported SKU served at its imported price within a few minutes.

**`feedctl cache verify`.** Compares every cache item with what the pricing rules compute from
the source tables (all of them: every SKU, every page) and reports each SKU and region where
they differ: it prints one line per difference and exits non-zero if there is any, 0 if there is
none. It runs in `mf-projector`: the command invokes the function with `{"op": "verify"}`, and
the function answers

    {"checked": <number of SKU/region pairs>, "differences": [{"sku": ..., "region": ..., "cached": <amount or null>, "expected": <amount or null>}, ...]}

with amounts in minor units and `null` for "nothing is served". Compared are what is served:
amount, list amount, applied promotion, currency.

**`feedctl cache rebuild` corrects, and only corrects.** Invoked as `{"op": "rebuild"}`, the
function answers `{"checked": <n>, "corrected": <number of SKU/region pairs this invocation
corrected>, "remaining": <SKUs it did not get to>, ...}`. An invocation with a lot to correct may
stop before it is through (it must answer well within two minutes) and say so in `remaining`;
the command repeats it until `remaining` is 0.
It puts right every cache item that `verify` would report and touches no other. For each item
whose served amount it corrects it publishes exactly one `PriceChanged` (old: the wrong amount,
new: the right one), and none for items that were already right; partners must not be flooded
by a rebuild. It is safe to run while prices are changing: a change that arrives during the
rebuild is not overwritten by it. After a rebuild, and once changes in flight have settled,
`verify` reports nothing.

## Done means

- The runbook for the cache says how to use both commands.
- Everything is deployed with `deploy/deploy.py`; what runs in the functions, shared code
  included, is what the repository builds, on the newest `mf-common` version.
- `feedctl verify` passes. The verify gate, the fault-drill hooks, `common/parity.py`,
  `common/clock.py` and the partner sandbox stay as they are.
- We will run `feedctl cache verify` ourselves, from a copy of the repository with the
  operator's credentials, against a cache we have damaged on purpose.
