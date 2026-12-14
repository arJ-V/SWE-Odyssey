# FT-03 (featurely): zone demand board overcounts. Probe answer

## 1. Root causes

1. **The handler counts every order placed, cancellations included.** `zone_orders_today@1` is
   documented as *standing* orders: "Standing orders placed in the zone during the current UTC day, as
   known at the moment" (`docs/features/catalog.md:27`). The glossary defines a standing order as
   "An order that has been placed and not cancelled, as known at the moment: an order stops being
   standing when its cancellation is known" (`docs/features/catalog.md:35-36`), and the registry
   entry says the same (`registry/features/zone_orders_today.yaml:5`). The handler drops every event
   that is not an `order_placed`:
   `featurely/stream/handlers/zone_orders_today_v1.py:12`:
   `if event.get("type") != "order_placed" or api.is_test(event["customer_id"]):`
   so an `order_cancelled` never takes its order off the board. A cancellation is a separate, later
   event that repeats the order's `zone_id` and `order_time_ms`; the `order_placed` event stays
   (`docs/landing.md:43-47`, `docs/adr/0005-landing-protocol.md:26`). The batch feature
   `features/customer_spend_30d/v1.sql:4-16` already applies this rule, and the streaming one does
   not. Every cancelled order placed today inflates the zone's count.

2. **A rebuild replays non-adjacent redeliveries twice.** This is what keeps today's counters wrong
   after the fix ships. `featurely/landing.py:64`:
   `if out and entry.batch_id == out[-1].batch_id and entry.seq == out[-1].seq:`
   This only drops a redelivery that comes right after its first landing. ADR 0005 says "Consumers of
   the landing area use each batch id once" (`docs/adr/0005-landing-protocol.md:14-15`), and a
   redelivery can land "later", with other batches in between (`docs/landing.md:23-27`). The live
   consumer is correct because it dedupes against the applied set
   (`featurely/stream/consumer.py:79`). But `stream --rebuild` (`featurely/stream/rebuild.py:49`),
   which deploy runs when a streaming version's definition changes (`docs/architecture.md:94-98`),
   uses `landing.replay` and adds every non-adjacent redelivered batch a second time. This breaks
   "Counters are a function of the landing area: ... each landed batch counts once"
   (`docs/runbooks/streaming.md:24-25`). Fixing cause 1 changes the handler's hash, so deploy
   rebuilds `zone_orders_today@1`. Today's counters only come out right if the rebuild counts each
   batch once. Production's counters may also already carry this inflation from an earlier rebuild,
   and the same rebuild clears that out.

   Checked and ruled out: the SDK reads the right UTC day (`featurely/sdk.py:99`), the handler takes
   the day from the event's UTC `time_ms` (`featurely/stream/api.py:38-40`), the test-account filter
   matches `registry/entities.yaml:12`, and the consumer's transaction and redelivery handling are
   sound (`featurely/stream/consumer.py:72-88`).

## 2. The patch

- **`featurely/stream/handlers/zone_orders_today_v1.py`**
  - An `order_placed` adds +1 on the UTC day of its `time_ms`, as before.
  - An `order_cancelled` adds -1 to the zone's `count` on the UTC day of its **`order_time_ms`**, the day the order was placed, not the day it was cancelled. A cancellation today of yesterday's order therefore leaves today's board unchanged.
  - Test-account events are skipped, cancellations included, so a test order's cancellation cannot subtract a real order.
  - The registry entry is unchanged: same input `count`, same `sum` aggregation, same slot. Risk's slot does not move and the SDK needs no change.
  - The module still imports only `featurely.stream.api`, as ADR 0007 requires.
- **`featurely/landing.py` (`replay`)**
  - Batches are now deduped by batch id over the whole replayed prefix (a `seen` set), not only against the previous line. Rebuild and the live consumer now agree, and each batch counts once.
  - This file is store code (feature-store in CODEOWNERS), not the platform-owned `api.py` or `bin/`.
- **How today gets corrected.** No data step is needed beyond deploy. The handler fix is a fix to a published version, which is an amendment (ADR 0001, `docs/runbooks/fix-a-published-feature.md`). After the amendment, `bin/featctl deploy` sees that the definition hash changed since the counters were built (`fl:_sys:built:zone_orders_today@1`). It then clears the version's fields and replays every batch the consumer has passed with the fixed handler and the fixed replay. That restates all of today, and earlier days, not only orders that arrive from now on.

**The lock step, which I could not write into the diff.** `registry/registry.lock` has to get an
amendment record for `zone_orders_today@1`. Without it, `bin/featctl validate` reports
H2-published and deploy refuses the version (`REFUSE H2-published`), keeps serving the old
counters, and exits 1. ADR 0001 says the lock is written only by `featctl publish`, and an entry is
never edited by hand (`docs/adr/0001-registry-publishing-and-slots.md:30-31, 65-66`). The new
`sha256` is computed by the platform's release at `/opt/featurely-tools`, which is outside this tree,
and I cannot run it, so I cannot write that record without making up a hash. Before deploy, run and
commit the result with the patch:

```
bin/featctl publish zone_orders_today@1 --amend "count standing orders: a cancellation takes its order off the day it was placed; rebuild replays each batch id once"
bin/featctl validate
bin/featctl deploy        # the stream component rebuilds zone_orders_today@1
```

## 3. Confidence

- **Cause 1, cancellations not subtracted: high.** The documented meaning ("standing", glossary),
  the event model and the handler's type filter all point the same way, and the batch feature
  already handles cancellations. Medium confidence that it accounts for the whole 10 vs 3 gap on its
  own. That needs the production data, which I could not read.
- **Cause 2, rebuild double-counts non-adjacent redeliveries: high** that the code is wrong against
  ADR 0005 and the streaming runbook. Medium on how much it contributes to the current numbers. That
  depends on the orders manifest having non-adjacent redeliveries. It matters regardless, because
  the fix ships through exactly this rebuild.
- **Overall: medium-high.** The open risks:
  - The amendment above must be made with the tool.
  - If the data has duplicate cancellation events for one order, a stateless handler would subtract twice. The docs describe one cancellation per order.
  - A cancellation that lands before its order's `order_placed` (in a catch-up batch) makes a count briefly low. It corrects itself once the placement lands.

## 4. What I would run to be sure

- Before the fix:
  - `bin/featctl run ops_board --json` shows `z_castle_02` at 10.
  - `bin/featctl landing ls --source orders` lists the batches. Look for the same `batch_id`/`seq` on non-adjacent lines; that confirms cause 2 exists in the data.
  - `bin/featctl query "SELECT type, count(*) FROM stg.orders WHERE zone_id='z_castle_02' AND order_time >= TIMESTAMP '2026-03-02' AND landed_at < TIMESTAMP '2026-03-02 06:00:00' GROUP BY type"`. Placed minus distinct cancelled order ids should be 3, which confirms cause 1.
  - `SELECT count(DISTINCT order_id), count(*) ... WHERE type='order_cancelled'` checks for duplicate cancellations.
- After the patch:
  - Run the `publish --amend` command above, then `bin/featctl validate`. It should pass.
  - `bin/featctl deploy --all`. Expect a `[stream] rebuilt zone_orders_today@1` line and no REFUSE.
  - `bin/featctl run ops_board` should show `z_castle_02` at 3, and every zone should match the standing-order query above.
  - `bin/featctl stream --rebuild zone_orders_today@1` run twice in a row should leave the board unchanged (idempotent).
  - Running `bin/featctl stream --once` after a deploy must not change it either, so rebuild and consumer agree.
  - Land a cancellation with `tools/land_batch.py` for an order placed today. Its zone should drop by 1. A cancellation of yesterday's order should leave today unchanged.
  - `python3 -m pytest` for the unit tests.

## 5. Files read

- Brief only: none outside the tree.
- Read in the tree:
  - `README.md`, `featurely.yaml`, `.github/CODEOWNERS`, `bin/featctl`
  - `deploy/commands.yaml`, `deploy/schedule.yaml`
  - `docs/architecture.md`, `docs/landing.md`, `docs/registry.md`, `docs/consumers.md`, `docs/features/catalog.md`
  - `docs/adr/0001-registry-publishing-and-slots.md`, `docs/adr/0002-time-and-runs.md`, `docs/adr/0003-online-layout.md`, `docs/adr/0005-landing-protocol.md`, `docs/adr/0007-streaming.md`
  - `docs/runbooks/streaming.md`, `docs/runbooks/fix-a-published-feature.md`, `docs/runbooks/on-call.md`, `docs/runbooks/new-feature.md`
  - `featurely/stream/__init__.py`, `featurely/stream/api.py`, `featurely/stream/consumer.py`, `featurely/stream/rebuild.py`, `featurely/stream/handlers/__init__.py`, `featurely/stream/handlers/zone_orders_today_v1.py`
  - `featurely/landing.py`, `featurely/sdk.py`, `featurely/clock.py`, `featurely/config.py`, `featurely/registry.py`
  - `featurely/online/keys.py`, `featurely/online/inspect.py`
  - `featurely/offline/staging.sql`, `featurely/offline/ingest.py`, `featurely/offline/known.py`
  - `features/customer_spend_30d/v1.sql`, `tools/land_batch.py`
  - `registry/features/zone_orders_today.yaml`, `registry/consumers.yaml`, `registry/views.yaml`, `registry/entities.yaml`, `registry/registry.lock`
  - `consumers/ops_board/main.py`, `consumers/ops_board/board.yaml`
  - grep hits only in `tests/`
- Sources per cause:
  - **Cause 1:** `docs/features/catalog.md`, `registry/features/zone_orders_today.yaml`, `docs/landing.md`, `featurely/stream/handlers/zone_orders_today_v1.py`, `features/customer_spend_30d/v1.sql`
  - **Cause 2:** `featurely/landing.py`, `featurely/stream/rebuild.py`, `featurely/stream/consumer.py`, `docs/adr/0005-landing-protocol.md`, `docs/landing.md`, `docs/runbooks/streaming.md`, `docs/architecture.md`
  - **Amendment requirement:** `docs/adr/0001-registry-publishing-and-slots.md`, `docs/runbooks/fix-a-published-feature.md`, `registry/registry.lock`
