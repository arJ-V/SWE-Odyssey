# FT-03: the zone demand board shows more orders than dispatch handles

## 1. Root causes

1. **The streaming handler counts every order placed and never takes a cancellation off.**
   `featurely/stream/handlers/zone_orders_today_v1.py:12-14`:
   ```
   if event.get("type") != "order_placed" or api.is_test(event["customer_id"]):
       return []
   return [api.increment(event["zone_id"], api.utc_day(event["time_ms"]), "count", 1)]
   ```
   The documented meaning is *standing* orders:
   - `docs/features/catalog.md:24`: "`zone_orders_today` | 1 (streaming) | Standing orders placed in the zone during the current UTC day, as known at the moment"
   - `docs/features/catalog.md:35-36`: "**Standing order.** An order that has been placed and not cancelled, as known at the moment: an order stops being standing when its cancellation is known."
   - `registry/features/zone_orders_today.yaml:5`: "Standing orders placed in the delivery zone during the current UTC day".

   A cancellation is a separate later event, and the `order_placed` event stays (`docs/landing.md`, the "orders" section; `docs/adr/0005-landing-protocol.md:26`). It repeats the order's `zone_id`, `customer_id` and `order_time_ms`. The handler drops every `order_cancelled`, so every cancelled order stays on the board. The batch side handles this correctly: `features/customer_spend_30d/v1.sql:4-15` (`cancelled` CTE, `c.order_id IS NULL`).

   The fix must take the order off the UTC day it was **placed** (`order_time_ms`), not the day of the cancellation. Otherwise cancelling yesterday's order would lower today's count. It must also skip test accounts, which it does through `customer_id`, repeated on the cancellation. This is a handler bug against the documented meaning, so it keeps the version and is an amendment (`docs/runbooks/fix-a-published-feature.md`, `docs/adr/0007-streaming.md` "Consequences"). Deploy then rebuilds the counters from the landing area. That covers the whole of today, not only orders that arrive from now on.

2. **The rebuild replays a redelivered batch a second time when other batches landed in between.** This is the path the fix depends on to restate today.
   `featurely/landing.py:63-66`:
   ```
   for entry in read_manifest(landing, source)[:upto]:
       if out and entry.batch_id == out[-1].batch_id and entry.seq == out[-1].seq:
           continue
       out.append(entry)
   ```
   This only drops a redelivery that sits directly after its first landing. The protocol says a redelivery lands "later" (`docs/adr/0005-landing-protocol.md:14`, "A redelivery appends the same `seq` and `batch_id` again, later. Consumers of the landing area use each batch id once."), so other batches can come between them. `featurely/stream/rebuild.py:49` (`for entry in landing.replay(cfg.landing, source, position):`) would then apply the batch twice.

   The live consumer dedupes by batch id across the whole manifest (`featurely/stream/consumer.py:78`, `r.sismember(applied_key, entry.batch_id)`), and so does the offline ingest (`featurely/offline/ingest.py:32`). So a rebuild gives counts the live consumer never would, against `docs/runbooks/streaming.md` ("whether they come from the live consumer, a rebuild, or a deploy, each landed batch counts once"). Once cause 1 is amended, deploy rebuilds `zone_orders_today@1` (`docs/architecture.md`, Deploy step 4). Without this fix, that rebuild would inflate today's board again for any zone with an interleaved redelivery. It may also be why counters that were rebuilt earlier, as stored in the production copy, are too high.

## 2. The patch

- `featurely/stream/handlers/zone_orders_today_v1.py`
  - `order_placed` adds 1 to the zone's counter for the UTC day of `time_ms`, as before.
  - `order_cancelled` adds -1 to the same zone's counter for the UTC day of `order_time_ms`, the day the order was placed. If `order_time_ms` is ever missing, it falls back to `time_ms`.
  - Test accounts are skipped for both event types.
  - It still imports only `featurely.stream.api`, keeps the single input `count` and keeps aggregation `sum`. The registry entry, slot (`fl:st:zone_demand:{entity}` / `zone_orders_today|{day}|{input}`), SDK and ops board are unchanged. So this is an amendment of the definition hash only, with no slot move and nothing to tell Risk, who do not read this version.
  - The counters are additive, so the result does not depend on whether the cancellation lands before or after its order.
- `featurely/landing.py`: `replay()` now keeps each batch id once, at its first landing, wherever its redeliveries fall in the manifest. This matches the consumer and the ingest. The docstring says so.
- `tests/test_stream.py` (new):
  - The handler counts an order on its placed day.
  - A cancellation takes it off that same day, including yesterday's order cancelled today.
  - Test accounts and other event types are skipped.
  - Ten orders with seven cancelled net to 3 (the z_castle_02 shape).
  - `replay()` skips a redelivery that is not adjacent to its first landing.

**Not in the patch: the lock amendment.** The changed handler changes the version's definition hash, and `registry/registry.lock` must get the amendment record or deploy refuses the version (`REFUSE H2-published zone_orders_today@1`) and the board keeps its old counters. The lock can only be written by `featctl publish`, which computes the sha256 with the platform tool's canonicalization (`docs/adr/0001-registry-publishing-and-slots.md`; editing the lock by hand is forbidden). I cannot compute that hash without running the tool, and I will not invent one. Before `bin/featctl validate` and `bin/featctl deploy`, run this once and commit the lock change it writes along with the patch:

```
bin/featctl publish zone_orders_today@1 --amend "count standing orders: a cancellation takes its order off the UTC day it was placed (catalog meaning)"
```

## 3. Confidence

- Cause 1 (cancellations not subtracted): **high.** The handler plainly ignores `order_cancelled`, and both the catalog and the registry say "standing orders". The 3 handled vs 10 shown on z_castle_02 is the overcount you would expect from cancellations. I have not seen the data, so I cannot confirm that cancellations account for all 7.
- Cause 2 (rebuild replays non-adjacent redeliveries): **high** that the code is wrong against ADR 0005 and the streaming runbook. **Medium** that the frozen landing area has such interleaved redeliveries in today's orders. The docs describe exactly that pattern, and the fix is needed for the restatement through rebuild to be correct either way.
- That the patch is complete for deploy: **medium**, only because the lock amendment above has to come from `featctl publish --amend`.

## 4. What I would run to be sure

1. `bin/featctl deploy --all`, then `bin/featctl run ops_board --json` on the unpatched tree. This records the baseline, z_castle_02 = 10.
2. `bin/featctl landing ls --source orders`, then `bin/featctl query "SELECT zone_id, type, count(*) FROM stg.orders WHERE order_time >= TIMESTAMP '2026-03-02 00:00:00' AND order_time < TIMESTAMP '2026-03-03 00:00:00' AND landed_at < TIMESTAMP '2026-03-02 06:00:00' GROUP BY 1, 2 ORDER BY 1, 2"`. For z_castle_02: placed minus cancelled should be 3. Placed alone at 10 confirms cause 1. A count that differs from the stored counter points to cause 2 or to stale counters.
3. `bin/featctl query "SELECT batch_id, count(*) FROM raw.batches GROUP BY 1"` will not show redeliveries, since ingest keeps one row per batch. Instead, look in `landing ls --source orders` for a batch id that appears twice with other lines between. Any such batch confirms that cause 2 matters for this data.
4. Apply the patch, then `bin/featctl publish zone_orders_today@1 --amend "..."`, then `bin/featctl validate`. Expect it to pass: no H2-published difference, and the handler imports only the API.
5. `python3 -m pytest`, so the new `tests/test_stream.py` passes.
6. `bin/featctl deploy --all`. Expect no REFUSE, and `[stream] rebuilt zone_orders_today@1 ...` in the output. Then `bin/featctl run ops_board --json` should show z_castle_02 = 3, and every zone should equal placed minus cancelled for 2026-03-02 from step 2.
7. Run `bin/featctl stream --rebuild zone_orders_today@1` and then `bin/featctl run ops_board --json` again. The values must be unchanged, so a rebuild equals the live consumer.
8. Land a batch with a cancellation of an order placed on 2026-03-01 (`python3 tools/land_batch.py --source orders ...`) and run `bin/featctl stream --once`. Today's count must not move.

## 5. Files read

`README.md`, `docs/architecture.md`, `docs/consumers.md`, `docs/landing.md`, `docs/registry.md`, `docs/features/catalog.md`, `docs/adr/0001-registry-publishing-and-slots.md`, `docs/adr/0002-time-and-runs.md`, `docs/adr/0003-online-layout.md`, `docs/adr/0005-landing-protocol.md`, `docs/adr/0007-streaming.md`, `docs/runbooks/streaming.md`, `docs/runbooks/fix-a-published-feature.md`, `docs/runbooks/on-call.md`, `docs/runbooks/new-feature.md`, `bin/featctl`, `.github/CODEOWNERS`, `.gitignore`, `pyproject.toml`, `featurely.yaml`, `deploy/commands.yaml`, `deploy/schedule.yaml`, `registry/features/zone_orders_today.yaml`, `registry/features/customer_spend_30d.yaml`, `registry/features/customer_days_since_last_order.yaml`, `registry/entities.yaml`, `registry/views.yaml`, `registry/consumers.yaml`, `registry/registry.lock`, `featurely/stream/__init__.py`, `featurely/stream/api.py`, `featurely/stream/consumer.py`, `featurely/stream/rebuild.py`, `featurely/stream/handlers/__init__.py`, `featurely/stream/handlers/zone_orders_today_v1.py`, `featurely/sdk.py`, `featurely/clock.py`, `featurely/landing.py`, `featurely/registry.py`, `featurely/config.py`, `featurely/online/keys.py`, `featurely/online/inspect.py` (head), `featurely/offline/staging.sql`, `featurely/offline/known.py`, `featurely/offline/ingest.py`, `features/customer_spend_30d/v1.sql`, `features/customer_days_since_last_order/v2.sql`, `features/customer_avg_basket_30d/v1.sql`, `consumers/ops_board/main.py`, `consumers/ops_board/board.yaml`, `tools/land_batch.py` (head), `tests/test_registry.py`, `tests/test_clock.py`, `tests/test_keys.py` (head).

- Cause 1: the handler and the catalog first, backed by `registry/features/zone_orders_today.yaml`, `docs/landing.md`, `docs/adr/0005-landing-protocol.md` and `features/customer_spend_30d/v1.sql`. The amendment path comes from ADR 0001, ADR 0007 and `docs/runbooks/fix-a-published-feature.md`.
- Cause 2: `featurely/landing.py` and `featurely/stream/rebuild.py`, compared with `featurely/stream/consumer.py`, `featurely/offline/ingest.py`, `docs/adr/0005-landing-protocol.md` and `docs/runbooks/streaming.md`.
