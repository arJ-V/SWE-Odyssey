# FT-03: zone demand board over-counts (z_castle_02: 3 handled, board says 10)

## 1. Root causes

1. **The streaming handler never takes cancelled orders back off the count.** `zone_orders_today@1`
   is documented as "Standing orders placed in the zone during the current UTC day, as known at the
   moment" (`docs/features/catalog.md:27`). A standing order is "placed and not cancelled ... an order
   stops being standing when its cancellation is known" (`docs/features/catalog.md:35-36`). The
   registry entry says the same: `registry/features/zone_orders_today.yaml:5`
   `Standing orders placed in the delivery zone during the current UTC day`. But the handler only
   counts placements and drops every cancellation:
   `featurely/stream/handlers/zone_orders_today_v1.py:12`
   `if event.get("type") != "order_placed" or api.is_test(event["customer_id"]):` / `return []`.
   A cancellation is a separate, later event. It repeats `order_id`, `zone_id` and `order_time_ms`,
   and the `order_placed` event stays in the data (`docs/landing.md:48-50`, ADR 0005
   "a cancellation or a refund is a new event"). So every cancelled order counts forever. The batch
   side already handles this correctly (`features/customer_spend_30d/v1.sql:4-17`, the `cancelled`
   CTE), which confirms what the house means by "standing".

2. **Rebuild double-counts a redelivered batch unless its redelivery is the very next manifest
   line.** The handler fix only reaches counters that are already stored (the request says "for the
   whole of today and not only for orders that arrive from now on") through deploy's rebuild of the
   version (ADR 0007, `featurely/stream/rebuild.py:47-56`). That rebuild replays
   `landing.replay(...)`, which drops a redelivery only when it is adjacent to the original line:
   `featurely/landing.py:64`
   `if out and entry.batch_id == out[-1].batch_id and entry.seq == out[-1].seq:`.
   A redelivery lands "later" (`docs/landing.md:28`, ADR 0005), often after other batches, and the
   live consumer correctly skips it by batch id (`featurely/stream/consumer.py:83`
   `if r.sismember(applied_key, entry.batch_id):`). So any non-adjacent redelivery is counted twice
   by a rebuild. The runbook rule is that "each landed batch counts once" whether counters come from
   the consumer, a rebuild or a deploy (`docs/runbooks/streaming.md:28-29`). If the production
   copy's counters were themselves last built by a rebuild, this bug may also explain part of today's
   inflation. In any case it would corrupt the rebuild that the fix in cause 1 triggers.

Not causes (checked): the SDK reads today's UTC field (`featurely/sdk.py:99`); `api.utc_day` and
`clock.utc_day` are UTC; the board reads only `zone_orders_today@1` through the SDK; test accounts,
member profiles included, are skipped (`featurely/stream/api.py:23`); the consumer itself
de-duplicates by batch id and works in one MULTI/EXEC per batch.

## 2. The patch

- `featurely/stream/handlers/zone_orders_today_v1.py`: `order_placed` still adds +1 to
  `utc_day(time_ms)`. `order_cancelled` now adds -1 to `utc_day(order_time_ms)`, the day the order
  was *placed*, not the day it was cancelled. So a cancellation today of yesterday's order leaves
  today's count alone, and a cancellation of today's order takes it off today's count no matter when
  it lands. Test accounts are still skipped for both event types. The handler imports only
  `featurely.stream.api` (ADR 0007), and the version, slot, inputs and aggregation are unchanged. The
  meaning is unchanged too: this makes the values match the documented meaning, so it is an
  amendment and not a new version (runbooks/fix-a-published-feature.md).
- `featurely/landing.py` (`replay`): drop every later line of a batch id already replayed, not only
  an adjacent one. This matches the consumer's applied set and offline ingest's first-landing rule
  (`featurely/offline/ingest.py:30-31`). A retried batch with a lower `seq` but a new batch id is
  still replayed.
- `tests/test_zone_orders_today.py` (new): unit tests for the handler (a cancellation undoes its
  order on the placement day, a cancellation of yesterday's order leaves today alone, test accounts
  are skipped) and for `replay` (a non-adjacent redelivery is replayed once, a retried lower-`seq`
  batch is kept, and the `upto` cut works).

**Not in the patch, and required before deploy: the lock amendment.** Changing the handler changes
`zone_orders_today@1`'s definition hash. Deploy and `validate` will then say
`REFUSE H2-published zone_orders_today@1` until the lock entry has an amendment record
(ADR 0001, `docs/runbooks/fix-a-published-feature.md`). That record is
`{sha256, slot, reason, at}`, and its `sha256` is computed by the platform tool's canonicalization,
which is not in this tree. The lock "is written by `featctl publish` only". I cannot compute the hash
statically, and a hand-written hash would be wrong and refused, so I did not fake one. The release
steps are:

```
bin/featctl publish zone_orders_today@1 --amend "count standing orders: an order_cancelled event takes its order off the day it was placed (catalog meaning)"
bin/featctl validate
bin/featctl deploy --all      # stream component: applies new batches, then rebuilds zone_orders_today@1 (hash changed)
bin/featctl run ops_board
```

The rebuild clears the version's fields and replays every batch up to the consumer's cursor (with
the fixed replay), so all of today is corrected, not only new orders. The slot is unchanged, so Risk
needs no heads-up (and Risk does not read this version).

## 3. Confidence

- Cause 1 (cancellations ignored): **high.** The code plainly drops `order_cancelled`, and the
  catalog, registry and glossary all define the feature as standing orders. I could not see the
  landing data, so I cannot confirm that 7 of z_castle_02's 10 orders today were cancelled. If they
  were not, there is another inflation source I did not find (for example the redelivery issue below
  in the restored counters, or duplicated cancellations, which a stateless handler would over-subtract).
- Cause 2 (non-adjacent redeliveries in rebuild): **medium-high** that the code is wrong. The
  docstring and the protocol say a redelivery lands later, not necessarily next. **Medium** that it
  contributes to today's 10, since that depends on how the restored counters were built. It
  definitely matters for the rebuild this fix triggers.
- The patch alone is not deployable without the amendment (see above). Confidence that deploy passes
  once the amendment is made: high.

## 4. What I would run to be sure

- `bin/featctl landing ls --source orders`, then `bin/featctl landing show <id>` for today's batches,
  or `bin/featctl query "SELECT type, count(*) FROM stg.orders WHERE zone_id='z_castle_02' AND order_time >= TIMESTAMP '2026-03-02' AND landed_at < TIMESTAMP '2026-03-02 06:00:00' GROUP BY type"`.
  Confirms cause 1 if this gives 10 placed and 7 cancellations of today's orders (10 - 7 = 3).
- `bin/featctl query "SELECT batch_id, count(*) FROM ..."`, or `landing ls`, looking for a batch id
  that appears on non-adjacent manifest lines. Confirms that cause 2 is live in the data.
- `python3 -m pytest` (the new tests cover both fixes).
- Amend as above, then `bin/featctl validate` (must pass) and `bin/featctl deploy --all` (no REFUSE;
  the stream log should print `rebuilt zone_orders_today@1`).
- `bin/featctl run ops_board --json`: z_castle_02 should read 3. Then compare every zone with a
  standing-orders query (placed today, `landed_at < now`, minus those whose `order_id` has a known
  cancellation) over `stg.orders`. Every zone should match.
- `bin/featctl stream --once` after landing a test cancellation by hand (`tools/land_batch.py`) for
  an order placed today. The board should drop by one.

## 5. Files read

README.md, featurely.yaml, registry/features/zone_orders_today.yaml, registry/registry.lock,
registry/entities.yaml, registry/consumers.yaml, registry/views.yaml,
featurely/stream/handlers/__init__.py, featurely/stream/handlers/zone_orders_today_v1.py,
featurely/stream/__init__.py, featurely/stream/api.py, featurely/stream/consumer.py,
featurely/stream/rebuild.py, featurely/landing.py, featurely/sdk.py, featurely/clock.py,
featurely/registry.py, featurely/config.py, featurely/online/keys.py, featurely/offline/staging.sql,
featurely/offline/known.py, featurely/offline/ingest.py (head), consumers/ops_board/main.py,
consumers/ops_board/board.yaml, features/*/v*.sql, tools/land_batch.py, tools/redis_top.py (head),
tests/test_known_at.py, tests/test_keys.py (head), pyproject.toml, bin/featctl, .github/CODEOWNERS,
deploy/commands.yaml, deploy/schedule.yaml, docs/architecture.md, docs/landing.md, docs/registry.md,
docs/consumers.md, docs/features/catalog.md, docs/adr/0001, 0002, 0003, 0005, 0006, 0007,
docs/runbooks/streaming.md, fix-a-published-feature.md, new-feature.md, on-call.md, online-store.md.

- Cause 1: zone_orders_today_v1.py, docs/features/catalog.md, registry/features/zone_orders_today.yaml,
  docs/landing.md, features/customer_spend_30d/v1.sql.
- Cause 2: featurely/landing.py, featurely/stream/rebuild.py, featurely/stream/consumer.py,
  docs/landing.md, docs/adr/0005-landing-protocol.md, docs/runbooks/streaming.md.
- The amendment requirement: docs/adr/0001, docs/runbooks/fix-a-published-feature.md,
  docs/adr/0007, docs/architecture.md (Deploy).
