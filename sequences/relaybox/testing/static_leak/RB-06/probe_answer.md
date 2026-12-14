# RB-06: per-subscription event type filters (`event_types`, `DELIVERY_STATE_SKIPPED`)

This is a feature request, not a bug, so the "root causes" below are the reasons the current system cannot do what the request asks. Each is a place where the code or a house rule gets in the way of the obvious implementation. I read the code only and ran nothing.

## 1. Root causes

1. **The API, the update mask and the store have no `event_types`.**
   - `api/relay/v1/subscriptions.proto:34`: `repeated Header headers = 9;` is the last field of `Subscription`. `api/proto.lock:691-741` confirms 1-9 are used, nothing is reserved, and 10 is free.
   - `internal/api/mask.go:14-19`: `subscriptionPaths` has only `description`, `paused`, `endpoint_id` and `headers`. `maskColumns` refuses anything else: `return nil, apierr.Invalid("update_mask", "unknown path %q", p)` (`mask.go:39`).
   - `internal/store/subscriptions.go:141`: `values := map[string]any{"description": s.Description, "paused": s.Paused, "endpoint_id": s.EndpointID}`. Even if the mask allowed the path, this would fail with `subscriptions has no settable column` (`:166`). `subscriptionColumns` (`:32`), `scanSubscription` (`:36`) and the `CreateSubscription` INSERT (`:44-46`) don't carry the field either.
   - `internal/api/subscriptions.go:22-24` (`toSubscription`), `:95-96` (create) and `:161-177` (update) don't map it.

2. **The schema has no column, no `skipped` state and no transitions into it.**
   - `db/migrations/0002_endpoints_subscriptions.sql:26-36`: `subscriptions` has no `event_types` column.
   - `db/migrations/0003_delivery_states.sql:4`: `CREATE TYPE delivery_state AS ENUM ('pending', 'scheduled', 'in_flight', 'succeeded', 'dead', 'held');`
   - `0003:12-24` plus `0012:4`: `delivery_transitions` has no row ending in `skipped`. The guard (`0003:38-41`) would refuse any such write with `RAISE EXCEPTION 'illegal delivery transition %->%' ... USING ERRCODE = 'RB001'`.
   - `api/relay/v1/admin.proto:24-32`: `DeliveryState` stops at `DELIVERY_STATE_HELD = 6;`. The comment on line 23 says "The database enum delivery_state has the same values", so both have to change together.
   - Once the enum is regenerated, `ListDeliveries` and `GetDelivery` map `skipped` without further changes: `internal/api/admin.go:67-69` and `:97-100` (`DeliveryState_value["DELIVERY_STATE_"+upper]`).

3. **The fan-out gives every event to every live subscription, as `pending`, and reads subscriptions without locking them.**
   - `internal/dispatch/fanout.go:55`: `'pending', 1, $2, jsonb_build_object(...)`. The state is hard-coded.
   - `fanout.go:58`: `JOIN subscriptions s ON s.tenant_id = e.tenant_id AND s.deleted_at IS NULL AND NOT s.paused`. There is no type predicate and no row lock.
   - Under ADR 0002 a skip has to be decided before dispatch. `docs/adr/0002-dispatch.md:46-47`: "A delivery that is decided not to be sent (expired, cancelled, or otherwise skipped) never gets a `dispatch_log` entry and never consumes a fairness quantum." So filtering cannot be left to the worker or the claim, because the claim appends `dispatch_log` (`publish.go:114`) and consumes quanta (`claim.go:128-134`). The fan-out has to insert unwanted deliveries directly as `skipped`.
   - Race: `fanOutOnce` reads subscriptions under its own snapshot and does not lock them. A narrowing `UpdateSubscription` that commits while the INSERT runs could leave new `pending` rows that its own skip statement never saw.

4. **Narrowing does nothing to unsent work, and several paths put a delivery back into a sendable state without checking whether the subscription still wants it.**
   - `internal/store/subscriptions.go:140-190`: `UpdateSubscription` writes the subscription, then calls `Touch` and `Emit`. It never touches `deliveries`.
   - `internal/worker/handle.go:91-97`: after a failed attempt the worker moves the delivery to `"held"` (probe) or `"scheduled"` and finishes it with `store.FinishDelivery(ctx, tx, d.ID, to, ...)` (`:99`). A delivery that was in flight while the subscription narrowed comes back as a retry and is sent later.
   - `internal/dispatch/claim.go:212-216`: `ExpireLeases` does `UPDATE deliveries SET state = 'pending' ... WHERE state = 'in_flight' AND lease_until < $1`. This is a second way back to a sendable state with no filter check.
   - `internal/dispatch/publish.go:68-84`: `PublishDirect` hands deliveries to workers "whatever their state" (`WHERE id = ANY($1)`, `:83`). The breaker ticker lists held deliveries first (`internal/breaker/probe.go:59-64` release, `:82-90` probe) and then publishes them. If a narrowing skips a held delivery in between, the move `skipped -> in_flight` hits the guard with RB001 and the whole release batch fails.
   - `cmd/relayctl/inspect.go:296-297`: `requeue-dead` does `UPDATE deliveries SET state = 'pending' ... WHERE id = $1 AND state = 'dead'`. It requeues dead deliveries whether or not the subscription still wants them.
   - Paths that need no change: the scheduled -> pending, pending/scheduled -> held and pending -> in_flight moves (`PromoteDueRetries` `claim.go:203-207`, `HoldBlocked` `:190-197`, the claim `:113-124`) all re-check `state` in their WHERE clause or lock with `FOR UPDATE ... SKIP LOCKED`. Once the narrowing marks a row `skipped`, they cannot pick it up.

5. **Replays, and the loader they share with the worker, ignore what the subscription wants.**
   - `docs/adr/0003-signing-and-replays.md`: "a delivery the subscription would not send now is not replayed."
   - `internal/api/admin.go:120-151`: `ReplayDelivery` loads the subscription with `worker.LoadSubscription` (`:136`) and sends unconditionally (`:141`).
   - `internal/worker/cache.go:121-124`: `LoadSubscription` reads `id, tenant_id, endpoint_id, paused, deleted_at IS NOT NULL, version` and no filter. ADR 0001 says "Whatever a worker needs of a subscription or endpoint to send must be read by the loader".
   - Side note, outside this request: neither the worker nor the replay looks at `Paused` or `Deleted` today.

6. **"A change applies to events ingested after `UpdateSubscription` returns" vs. a fan-out that applies the configuration current at fan-out time.**
   - The fan-out runs asynchronously from the outbox (`fanout.go:30-32`, loop every 100 ms, `loops.go:33`) and applies whatever configuration is current at that moment.
   - Narrowing is fine: an event ingested before the change but fanned out after it is something the subscription "no longer wants and has not been sent yet", so `SKIPPED` is right.
   - Widening is the problem: an event ingested before the change but fanned out after it, for example while the dispatcher was down, would be delivered under the new, wider filter. Under the stricter reading of the request that event should not be delivered.

Validation needs no new rule. The house rule for event types already exists at `internal/api/events.go:21-22`: `var eventType = regexp.MustCompile(`^[a-z0-9_]+(\.[a-z0-9_]+)*$`)`. A prefix pattern is that regex followed by `\.\*`.

## 2. Patch plan

### API (ADR 0005: additive only)
- **`api/relay/v1/subscriptions.proto`**: add to `Subscription`:
  ```proto
  // The event types the subscription receives: exact types ("invoice.paid") or prefix patterns
  // ("invoice.*": every type that starts with "invoice."). Empty: every type. An event it does not
  // want gets a delivery in state SKIPPED and is never sent. A change applies to events ingested
  // after UpdateSubscription returns; what it no longer wants and was not sent yet (retries and
  // held deliveries included) becomes SKIPPED.
  repeated string event_types = 10;
  ```
- **`api/relay/v1/admin.proto`**: add `DELIVERY_STATE_SKIPPED = 7;` with a comment that the subscription did not want the event, it was never sent and it has no `dispatch_log` entry.
- Run `relayctl gen` to regenerate `gen/relay/v1/*.pb.go` and `api/gen.sum` (H2-gen-stale), then `relayctl proto-lint`, then `relayctl proto-lint --update` to record the new `api/proto.lock`. No new rpc, so `api/rpc_registry.yaml` stays as it is.

### Schema (never edit 0001-0012; record both new migrations with `relayctl migrate sum`)
- **`db/migrations/0013_delivery_skipped.sql`**: `ALTER TYPE ... ADD VALUE` can't be used in the same transaction that adds it, so this migration must be non-transactional. Every statement is idempotent so a retry after a partial apply succeeds.
  ```sql
  -- relay:no-transaction
  -- A delivery its subscription does not want (event_types): recorded, never sent (ADR 0002).
  ALTER TYPE delivery_state ADD VALUE IF NOT EXISTS 'skipped';
  INSERT INTO delivery_transitions (from_state, to_state) VALUES
      (NULL, 'skipped'),          -- fan-out: an event the subscription does not want
      ('pending', 'skipped'),     -- the subscription narrowed its types
      ('scheduled', 'skipped'),
      ('held', 'skipped'),
      ('in_flight', 'skipped')    -- a failed attempt whose retry it no longer wants; lease expiry
  ON CONFLICT DO NOTHING;
  ```
  `delivery_transitions` is the one table a migration may write (db/README.md; C9 `schemaData`).
- **`db/migrations/0014_subscription_event_types.sql`** (transactional, schema only):
  ```sql
  ALTER TABLE subscriptions ADD COLUMN event_types text[] NOT NULL DEFAULT '{}';
  -- root cause 6 (strict reading): the filter before the last change, and an outbox seq taken at it
  ALTER TABLE subscriptions ADD COLUMN event_types_prev text[];
  ALTER TABLE subscriptions ADD COLUMN event_types_seq bigint;
  CREATE FUNCTION event_type_wanted(patterns text[], event_type text) RETURNS boolean
      LANGUAGE sql IMMUTABLE AS $$
      SELECT cardinality(patterns) = 0 OR EXISTS (
          SELECT 1 FROM unnest(patterns) p
          WHERE p = event_type OR (right(p, 2) = '.*' AND starts_with(event_type, left(p, -1))))
  $$;
  ```
  - Don't use `LIKE`: `_` is a LIKE wildcard and type words may contain `_`.
  - `'{}'` means every type, so existing subscriptions keep today's behaviour. The constant default is a metadata-only change, there is no backfill and no ops step is needed (ADR 0009).
  - The seeds (`db/seed/04_subscriptions.sql`, explicit column list) need no change.

### Matching and validation in Go
- **New small package, e.g. `internal/eventtypes`** (or functions in `internal/api` and `internal/store`):
  - `Valid(entry) bool`: the `^[a-z0-9_]+(\.[a-z0-9_]+)*$` regex from `internal/api/events.go:22`, or the same regex followed by `\.\*`.
  - `Wants(patterns []string, typ string) bool`: the same semantics as the SQL function.
  - A table test that both agree on cases such as: `invoice.*` vs `invoice`, `invoice.paid`, `invoice.paid.late` and `invoicex.paid`; entries containing `_`; the empty list.
- **`internal/api/subscriptions.go`**:
  - Add `eventTypes(in []string) ([]string, error)`. It returns `apierr.Violations` with one violation per bad entry: field `subscription.event_types[i]`, description `%q is not an event type ("invoice.paid") or a prefix pattern ("invoice.*")`. The entry is quoted, so it appears in the status message.
  - Call it in `CreateSubscription` before `TxFrom`. In `UpdateSubscription`, call it only when `masked(mask, "event_types")`, before `InTx`, the same way headers are handled. Then set `next.EventTypes`.
  - `toSubscription` returns `EventTypes`. Map a nil slice to `[]string{}` before storing, because pgx encodes a nil `[]string` as NULL and the column is NOT NULL.
- **`internal/api/mask.go`**: add `"event_types": "event_types"` to `subscriptionPaths`.

### Store
- **`internal/store/subscriptions.go`**:
  - Add `EventTypes []string` to `Subscription`. Add it to `subscriptionColumns` and `scanSubscription`, and to the `CreateSubscription` INSERT.
  - In `UpdateSubscription`, handle the column `event_types` like this, inside the existing transaction (which already calls `Touch` and `Emit`):
    ```sql
    UPDATE subscriptions SET event_types = $2, event_types_prev = event_types,
           event_types_seq = nextval(pg_get_serial_sequence('outbox_events', 'seq'))
    WHERE id = $1 AND deleted_at IS NULL
    ```
    This takes the row lock first. Then run:
    ```sql
    UPDATE deliveries d SET state = 'skipped', updated_at = $2
    FROM events e
    WHERE d.subscription_id = $1 AND e.id = d.event_id
      AND d.state IN ('pending', 'scheduled', 'held')
      AND NOT event_type_wanted($3, e.type)
    ```
    - This is a plain UPDATE on an internal table, so H1 and H5 do not flag it. H5 only flags SELECT/WITH queries outside `claim.go`.
    - The update must stay one transaction and keep the order "subscriptions row, then deliveries". Then by the time `UpdateSubscription` returns, every unsent delivery it no longer wants is already `SKIPPED`, and the lock order matches the other paths below.
    - Optionally add `"event_types"` and the number skipped to the `subscription.updated` change data for the audit trail.

### Dispatcher
- **`internal/dispatch/fanout.go`**:
  - Pass the outbox seqs together with the event ids: `unnest($1::text[], $3::bigint[]) WITH ORDINALITY AS b(event_id, seq, ord)`.
  - Before the INSERT, lock the tenants' live subscriptions:
    `SELECT 1 FROM subscriptions WHERE tenant_id IN (SELECT tenant_id FROM events WHERE id = ANY($1)) AND deleted_at IS NULL ORDER BY id FOR SHARE`.
    This conflicts with the `UPDATE subscriptions` in `UpdateSubscription`, so one of them waits. If the fan-out commits first, the update's skip statement sees its rows. If the update commits first, the INSERT's new snapshot sees the new filter. That closes the race in root cause 3.
  - Set the state with a CASE:
    ```sql
    CASE WHEN event_type_wanted(s.event_types, e.type)
              AND (s.event_types_seq IS NULL OR b.seq > s.event_types_seq
                   OR event_type_wanted(COALESCE(s.event_types_prev, '{}'), e.type))
         THEN 'pending' ELSE 'skipped' END::delivery_state
    ```
    An event ingested before the last change gets "old AND new". After a narrowing that skips what is no longer wanted; after a widening it does not deliver an event ingested before the change (root cause 6). Keep the paused, deleted and disabled-endpoint joins as they are: those still produce no row at all.
  - Update the comment on `fanOut`.
- **`internal/dispatch/claim.go`, `ExpireLeases`**: in one transaction, first lock the affected subscriptions `FOR SHARE` (subscriptions before deliveries, same order as everywhere else), then
  `SET state = CASE WHEN event_type_wanted(s.event_types, e.type) THEN 'pending' ELSE 'skipped' END ... FROM subscriptions s, events e`.
  This code is in `claim.go`, so H5 is satisfied.
- **`internal/dispatch/publish.go`, `PublishDirect`**: add `AND state IN ('held', 'in_flight')` to the UPDATE at `:80-84`, so a delivery skipped after `HeldFor` or `OldestHeld` read it is dropped instead of failing the batch with RB001 or being sent. `probe()` (`internal/breaker/probe.go:82-88`) already falls back to the next held delivery when `probe_delivery_id` is no longer held or in flight. No write to `endpoint_breakers` is needed outside `internal/breaker` (H4).

### Worker
- **`internal/worker/handle.go`, `deliver`**: inside the finishing `store.InTx`, before `breaker.Report` and `FinishDelivery`, read the subscription's filter under the same lock order:
  `SELECT s.event_types FROM subscriptions s WHERE s.id = $1 FOR SHARE`.
  If `to` would be `"scheduled"` or `"held"` and `eventtypes.Wants(types, event.Type)` is false, finish as `"skipped"` (in_flight -> skipped). Still record the attempt, which really happened, and still report the outcome to the breaker.
  - Do **not** skip before sending. A job in flight already has its `dispatch_log` entry, the record of what was sent (ADR 0002). Treat in flight as already sent.
- **`internal/worker/cache.go`**: add `EventTypes []string` to `SubscriptionConfig` and read `event_types` in `LoadSubscription` (ADR 0001 loader rule). The version bump from `Touch` already makes workers reload it.

### Replays and tooling
- **`internal/api/admin.go`, `ReplayDelivery`**: after `LoadSubscription`, if `!eventtypes.Wants(sub.EventTypes, event.Type)`, return `apierr.FailedPrecondition("subscription %s does not take events of type %q", ...)` and do not send. This applies to SKIPPED deliveries as well, unless the subscription has since widened (ADR 0003).
- **`cmd/relayctl/inspect.go:296`** (`requeue-dead`): add `AND event_type_wanted(...)` through a join or subquery, so it does not requeue deliveries the subscription no longer wants. Add `skipped` to the `--state` help text at `:266`.

### Docs
- `docs/architecture.md` "An event's way" step 2: one delivery per live subscription, `skipped` when its `event_types` don't match.
- `docs/adr/0002-dispatch.md`: add `skipped` to the delivery states, list its transitions (migration 0013) and add a History entry.
- Optionally note in `docs/runbooks/endpoint-outage.md` that held deliveries can become `skipped`.

### Release
1. `relayctl gen`, `relayctl proto-lint --update`, `relayctl migrate sum`.
2. `relayctl verify`, `relayctl proto-lint`, `go test ./...`.
3. `relayctl deploy --rehearse HEAD`.
4. `relayctl deploy --all`, then `relayctl down && relayctl up`.
   - API, dispatcher and worker all change. An old dispatcher would still fan out unwanted events as `pending`, so restart all of them together.

No ops step, no NATS change and no new outbox kind are needed: `subscription.updated` already covers the change (`api/events/kinds.yaml:24-26`).

## 3. Confidence
- **1 (API, mask, store missing the field): high.** Read directly. The mask refusal and the store's `values` map are explicit.
- **2 (schema, enum, transitions, guard): high.** The guard and the transition table are explicit. Whether `ALTER TYPE ... ADD VALUE` needs a non-transactional migration depends on the Postgres version: new values can't be used in the transaction that adds them. The repo already uses `UNIQUE NULLS NOT DISTINCT`, so it is PG 15 or later. A separate no-transaction migration is the safe choice either way.
- **3 (fan-out unconditional, skip must come before dispatch, unlocked read): high** for the missing filter and for ADR 0002 ruling out worker or claim filtering. **Medium-high** that the fan-out/update race is real and that `FOR SHARE` closes it. This is reasoning about READ COMMITTED; I have not run it.
- **4 (no skip on narrowing; paths back to a sendable state): high** for the update path and the worker's scheduled/held finish. **Medium** for lease expiry and requeue-dead, which are edge paths. **Medium** for the `PublishDirect` race with `HeldFor` (narrow window, but RB001 would fail the whole release batch).
- **5 (replay and loader): high.** The ADR 0003 sentence is explicit and `ReplayDelivery` sends unconditionally.
- **6 (ingest-time semantics when widening): medium.** It depends on how strictly "applies to events ingested after `UpdateSubscription` returns" is read. The `event_types_prev`/`event_types_seq` design keeps only one previous filter, so with two changes inside one fan-out lag it approximates. A history table would be exact. Without this part, narrowing is still correct; only the widening edge case is affected.

## 4. What I would run to be sure
- **Gates.** `relayctl gen && relayctl proto-lint && relayctl verify` should report 0 findings. That confirms H1 (writes to `subscriptions` in `InTx` with `Emit`), H5 (no SELECT of dispatchable deliveries outside `claim.go`), C1, C4 and C9 (only `delivery_transitions` rows written in migrations). `relayctl deploy --rehearse HEAD` checks 0013 and 0014 on top of the previous release's data, including the 30 held deliveries and the open breaker for `ep-ember-ledger`.
- **Validation.**
  - `CreateSubscription` with `event_types: ["invoice.paid", "Invoice.*", "invoice.", "*", "a..b"]` should return InvalidArgument, with field violations `subscription.event_types[1..4]`, each quoting its entry.
  - `UpdateSubscription` with mask `event_types` should be accepted, and mask `event_typez` should be refused on `update_mask`.
  - `GetSubscription` should return the list exactly as stored; `[]` means every type.
- **Fan-out.** Set `sub-aurora-01` to `["trip.*"]`, then `relayctl emit --tenant t-aurora --type invoice.paid`. `Admin.ListDeliveries(subscription_id=sub-aurora-01, state=SKIPPED)` should show the delivery, `relayctl mock-receiver requests aurora-orders` should show no request for it, and `dispatch_log` should have no row for it. A `trip.completed` event should still be delivered.
- **Narrowing with retries and held deliveries.**
  - Narrow `sub-ember-01` to `["ledger.entry_posted"]`. `dlv-seed-held-01` (`ledger.archived`) should become SKIPPED at once.
  - Advance the clock past the breaker cooldown. The probe should go to `dlv-seed-held-02`, not 01, and the breaker ticker log should show no RB001.
  - Script 503s on an endpoint, let a delivery become `scheduled`, narrow, then `relayctl clock advance`. The delivery should be SKIPPED with no new attempt.
  - Narrow while a delivery is in flight to an endpoint scripted with `--delay 6s --status 503`. It should end SKIPPED, not scheduled.
- **Race (cause 3).** Emit a burst of events, say 500, while issuing a narrowing update in a loop. Every delivery the final filter does not want, made after the last update returned, should be SKIPPED, and nothing should arrive at the receiver for those types after the last update returned.
- **Widening (cause 6).** Stop the dispatchers (`relayctl down`, or stop just the dispatcher), ingest `invoice.paid` while the filter is `["trip.*"]`, widen to `[]`, start the dispatchers again. Under the strict reading the event should be SKIPPED, and later events should be delivered.
- **Replay.** `ReplayDelivery` on a SKIPPED delivery, or one whose type was dropped, should return FailedPrecondition with nothing received. After widening it should send.
- **Fairness.** `relayctl fairness-report` and `dispatch_log` counts should not change because of skipped deliveries.

## 5. Files read
- Docs: `README.md`, `docs/architecture.md`, every `docs/adr/0001-0010`, `docs/runbooks/release.md`, `endpoint-outage.md`, `retire-a-path.md`, `local-receivers.md` (first part), `db/README.md`. `docs/signing.md`: headings only.
- API: `api/relay/v1/subscriptions.proto`, `admin.proto`, `common.proto`, `events.proto`, `api/rpc_registry.yaml`, `api/events/kinds.yaml`, `api/gen.sum`. `api/proto.lock`: the Subscription, Event and Delivery messages, the enums, and a grep for reserved numbers.
- DB: all of `db/migrations/0001-0012`, `db/migrations.sum`, `db/internal_tables.yaml`, `db/sealed.yaml`, `db/seed/04_subscriptions.sql`, `db/seed/05_history.sql`, `db/seed/singletons.sql`. Grep only: `db/seed/03_endpoints.yaml`, `db/seed/receivers.yaml`.
- Code: `internal/api/subscriptions.go`, `mask.go`, `admin.go`, `events.go`, `server.go`; `internal/store/subscriptions.go`, `deliveries.go`, `tx.go`, `events.go`; `internal/dispatch/fanout.go`, `claim.go`, `dispatcher.go`, `publish.go`, `sweep.go`, `loops.go`, `changes.go`; `internal/worker/worker.go`, `cache.go`, `handle.go`; `internal/breaker/probe.go`, `breaker.go`, `machine.yaml`; `internal/ops/rebuild_breakers.go`; `deploy/ops/0002_rebuild_breakers.yaml`; `pkg/apierr/apierr.go`.
- Tooling: `cmd/relayctl/deploy.go` (migrations, no-transaction mode, ops, rehearse); `cmd/relayctl/inspect.go` (grep: deliveries list and requeue-dead); `tools/gate/gate.go`, `h1.go`, `h2.go`, `h5.go`, `conventions.go`, `allowlist.yaml`; `tools/gate/helpers.go` (sqlWrites, inTransaction); `tools/protolint/lock.go` (Compare).

Which files told me what:
- Cause 1: `subscriptions.proto`, `proto.lock`, `mask.go`, `store/subscriptions.go`, `api/subscriptions.go`.
- Cause 2: `0003_delivery_states.sql`, `0012`, `0002`, `admin.proto`, `api/admin.go`, `db/README.md`, `cmd/relayctl/deploy.go`.
- Cause 3: `fanout.go`, `publish.go`, `claim.go`, ADR 0002, ADR 0001.
- Cause 4: `store/subscriptions.go`, `worker/handle.go`, `store/deliveries.go`, `claim.go`, `publish.go`, `breaker/probe.go`, `cmd/relayctl/inspect.go`, `db/seed/05_history.sql`, `internal/ops/rebuild_breakers.go`.
- Cause 5: `api/admin.go`, `worker/cache.go`, ADR 0003, ADR 0001.
- Cause 6: `fanout.go`, `loops.go`, `store/events.go`, `store/tx.go`, `0004_events_outbox.sql`.
- Gate and release constraints for the plan: `tools/gate/*`, `tools/protolint/lock.go`, ADR 0005, ADR 0009, `docs/runbooks/release.md`.
