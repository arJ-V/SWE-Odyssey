# RB-03: one tenant's backlog starves every other tenant

## 1. Root causes

1. **Batch claim mode serves the 500 deliveries that have been due longest, across all tenants.** A 5,000-event import fills batch after batch with one tenant's work, and nobody else is served until it drains. The mode is a live setting that the send loop reads every cycle, and the tree has no guard against it.
   - `internal/dispatch/dispatcher.go:178-182`: `mode, err := store.ClaimMode(ctx, d.pool)` … `if err := d.claim.SetMode(mode); err != nil {`
   - `internal/dispatch/claim.go:82-83`: `if c.mode == "batch" {` / `return c.nextBatch(ctx, tx, now, capacity)`
   - `internal/dispatch/claim.go:177-179`: `SELECT d.id FROM deliveries d WHERE d.state = 'pending' AND d.next_attempt_at <= $1 ORDER BY d.next_attempt_at, d.seq LIMIT $2`, with `batchSize` = 500 (`claim.go:21`). There is no per-tenant term, and the batch is "served until it is empty" (`claim.go:32-33`).
   - The ADR admits the problem: `docs/adr/0002-dispatch.md:34-35`: "a tenant whose work became due later waits behind the whole batch".
   - Assumption: I believe production's `dispatch_settings.claim_mode` is `batch`, set by a pruned ops step. I could not confirm this because there is no database to read (see 4).

2. **New tenants get no `tenant_quotas` row, and fair mode does not serve a tenant without one.** This is why fair mode can't simply be switched back on. It is also the likely reason someone moved to batch mode in the first place.
   - `internal/api/admin.go:51`: `t, err := store.CreateTenant(ctx, store.TxFrom(ctx), store.Tenant{...})` is the only thing the handler writes.
   - `internal/store/tenants.go:30`: `INSERT INTO tenants (id, name, plan, created_at) …`. There is no quota row. A grep for `tenant_quotas` shows only the console's `SetQuotaNoted` (`internal/console/quotas.go:76`) and the dev seed write it.
   - `internal/dispatch/claim.go:89`: `SELECT q.tenant_id, q.weight, … FROM tenant_quotas q`. Only tenants with a quota row are candidates.
   - `docs/adr/0002-dispatch.md:32`: "A tenant without a `tenant_quotas` row is not served". `docs/adr/0002-dispatch.md:57`: "fair mode, with quota rows made at tenant setup". The code no longer does this.

3. **Retries and breaker releases skip the fair claim and the in-flight cap.** They are published straight to the workers, globally ordered and up to 500 at a time. They also fill the dispatcher's in-flight slots, so the send loop has no room left for anyone else.
   - `internal/dispatch/sweep.go:16-20`: `due, err := d.claim.DueRetries(ctx, d.pool, clock.Now(), 500)` … `return retry.Redrive(ctx, d.pool, d.pub, due)`
   - `internal/dispatch/claim.go:239-241`: `WHERE d.state = 'scheduled' AND d.next_attempt_at <= $1 ORDER BY d.next_attempt_at, d.seq LIMIT $2`. This has no tenant term.
   - `internal/retry/redrive.go:39`: `return hand.PublishDirect(ctx, ids, "retry")`. `internal/dispatch/publish.go:79-83` marks them all `in_flight` with `lease_owner = $2`, with no capacity check.
   - `internal/breaker/probe.go:54-67`: `closed, err := d.ClosedWithHeld(ctx, pool)` … `d.PublishDirect(ctx, held, "release")`. Every held delivery of an endpoint goes out at once.
   - Those rows count against the process cap: `claim.go:67` (`state = 'in_flight' AND lease_owner = $1`) and `claim.go:78-80` (`capacity := c.maxInFlight - inFlight; if capacity <= 0 { return nil, nil }`). So one tenant's retry storm or released backlog leaves the send loop with zero capacity. The jobs also wait in the single FIFO `workers` consumer (`deploy/nats/streams.yaml:5-15`) ahead of everyone else's.
   - First attempts and retries take separate paths, so a tenant's deliveries do not go out in due order. The sweep and the ticker also keep publishing while dispatch is paused (`docs/adr/0002-dispatch.md:51-52`).

4. **The deficit-round-robin plan ignores weights whenever the cycle is short of capacity, which is always the case under a backlog.** Each cycle's capacity is only the slots freed since the last cycle (`claim.go:78`).
   - `internal/dispatch/fairq.go:42-43`: `first := q.start % len(due)` / `q.start++`. The tenant that goes first rotates.
   - `internal/dispatch/fairq.go:48-56`: `earned := q.deficit[t.Tenant] + quantum*t.Weight` (capped at `4 * quantum * t.Weight`), then `n := earned; if n > left { n = left }`.
   - Whoever is first takes the whole short cycle, so tenants get equal turns rather than weighted shares. Example: weights 3 and 1 with about 8 free slots per cycle split 50/50. That breaks "its share … as its plan, or its contract, provides".

## 2. The patch

- **`internal/dispatch/claim.go`**
  - Batch mode is removed: `batchSize`, `SetMode`, `nextBatch` and the `mode`/`batch` fields are gone, and a new `claimMode = "fair"` constant replaces them. The send loop no longer reads `claim_mode`, so no setting can bring batch back.
  - The fair claim now covers every due delivery: `pending`, `scheduled` (retries) and `held` behind a breaker that has closed again. Each tenant's deliveries are taken in one order, `next_attempt_at, seq`, inside the existing per-tenant `LATERAL … FOR UPDATE SKIP LOCKED`.
  - A scheduled delivery is claimed as attempt+1 with kind `retry`. A held one has kind `release`.
  - The tenant query also returns each tenant's due count, capped at the cycle's capacity.
  - Expedite (ADR 0014) is kept: expedited tenants get at most half the cycle's claims and no more than the others claimed. When they have less due than that, the rest now goes to the others.
  - `DueRetries`, `HeldFor` and `ClosedWithHeld` are removed.
- **`internal/dispatch/fairq.go`**: rewritten as weighted fair queueing.
  - Each claim goes to the tenant with due work whose pass is lowest. A tenant's pass advances by `strideUnit/weight` per delivery granted.
  - A tenant that comes due starts at the queue's virtual time, so it is served in its first cycle whatever the backlog.
  - Banked credit is bounded by `RELAY_FAIR_QUANTUM` deliveries per unit of weight.
  - `Settle` refunds grants that were not claimed (another process took them), so "never consumes a fairness quantum" still holds.
  - `splitByWeight` divides the expedite bound among expedited tenants by weight.
- **`internal/dispatch/publish.go`**: `Dispatch` uses the claim's kind. The `UPDATE` counts a scheduled delivery's next attempt the same way the claim did: `attempt = CASE WHEN state = 'scheduled' THEN COALESCE(attempt, 0) + 1 ELSE COALESCE(attempt, 1) END`.
- **`internal/dispatch/sweep.go`, `internal/retry/redrive.go` (deleted), `internal/breaker/probe.go`, `internal/dispatch/dispatcher.go`, `internal/dispatch/loops.go`**
  - The sweep now only expires leases.
  - The breaker ticker only moves breakers to half-open and sends probes. Releases are claimed by the send loop, in due order and within the tenant's share.
  - The `breaker.Dispatch` interface shrinks to `OldestHeld` and `PublishDirect`.
  - The dispatcher stops reading `claim_mode` and reports `fair` in its status.
- **`internal/console/quotas.go`**: new `ProvisionQuota(ctx, tx, tenant)`.
  - It creates a quota row with the tenant's plan weight (from `plans`) and `max_in_flight` 500, and emits `tenant.updated` in the same store transaction (ADR 0001).
  - An existing row is never touched, so contract weights survive.
- **`internal/api/admin.go`**: `CreateTenant` calls `console.ProvisionQuota` in the request's transaction. Every tenant signed up from now on is served immediately.
- **`internal/ops/restore_fair_dispatch.go` and `deploy/ops/0500_restore_fair_dispatch.yaml`**: a new `go` ops step, as ADR 0011 requires for console data.
  - It gives every existing tenant without a quota row its plan's weight, one console transaction each, each with an audit entry.
  - It records `claim_mode = fair` in `dispatch_settings`, with a note.
  - It can safely be run again.
- **`cmd/relayctl/inspect.go`, `internal/store/deliveries.go`**: `relayctl dispatch status` shows any other `claim_mode` value as retired and ignored.
- **Docs**: ADR 0002 (fair dispatch section and History), ADR 0004, ADR 0010, `docs/architecture.md`, `docs/runbooks/endpoint-outage.md` and the `RELAY_FAIR_QUANTUM` comment in `deploy/services.yaml` now describe the new behaviour.
  - The documented rules are kept: plan weights, operator contract weights with notes, "a tenant without a row is not served", the expedite bound and due order within each tenant.
- **Not changed**: no migration and no schema change. `delivery_transitions` already allows `scheduled→in_flight` and `held→in_flight`.

## 3. Confidence

- **Cause 1: medium.** The code mechanism is certain and matches "no other tenant got a single webhook" for as long as the backlog lasted. I can't read `dispatch_settings` in production to confirm it says `batch`. The patch fixes this either way, because the setting is no longer read.
- **Cause 2: high.** This is a code fact (grep shows nothing writes `tenant_quotas` at signup), and the ADR says the rows should be made at setup. "The ones we sign up from now on included" points straight at it.
- **Cause 3: medium-high.** The bypass is certain. Whether it played a part yesterday depends on how t-cobalt's endpoint answered (429s or timeouts create retries; 5xx opens the breaker and the release later floods). It breaks the request's rules either way.
- **Cause 4: high on the behaviour, medium on its role yesterday.** It does not cause total starvation, but it breaks weighted shares under load.
- **Patch risk: medium.**
  - I could not compile or run anything. I checked by reading that every old-side line matches the tree and that hunk counts are right.
  - The rules of the house gate `relay-gate` are not visible to me.
  - The ops step number `0500` was picked without seeing the ledger. Deploy refuses a step numbered at or below the highest applied one, and every earlier step has been pruned from the tree. If `relayctl ops list` shows a step at 0500 or above, renumber it above the highest before shipping.
  - The backfill also gives a quota row to any tenant that was deliberately left without one. Nothing in the tree can remove a row, so I treated every missing row as the signup bug.

## 4. What I would run to be sure

- `bin/relayctl dispatch status`. Seeing `claim mode: batch` before the deploy confirms cause 1. After the deploy it should say `fair`.
- `bin/relayctl quotas list`. Lines saying `no quota row` for recently signed-up tenants confirm cause 2. After the deploy none should remain, and existing weights and notes should be unchanged.
- `bin/relayctl ops list`. This shows the highest applied step; renumber `0500` if needed. It may also show the step that set batch mode.
- `bin/relayctl verify`, `go test ./...`, then `bin/relayctl deploy --rehearse HEAD`. This upgrades a copy of production and runs the ops step against its real data. Then `bin/relayctl deploy --all` and `relayctl down && relayctl up`.
- **Starvation scenario.**
  - Create `t-a` (basic), `t-b` (pro) and `t-c` (enterprise) with `Admin.CreateTenant`, each with an endpoint on `relay-mockrx`.
  - Run `relayctl emit --tenant t-a --count 5000`, then a trickle for `t-b` and `t-c`.
  - `relayctl fairness-report --since <seq>` should show `t-b` and `t-c` dispatched from the first cycles. While all three are backlogged, shares should be about 1:2:3, and `quotas list` should show their rows.
  - Before the fix (with batch mode), `t-b` and `t-c` get nothing until `t-a` drains.
- **Order check.** `relayctl deliveries list --tenant t-b` against the order in `dispatch_log` should be by `next_attempt_at, seq` for first attempts, retries and releases alike.
- **Retry-storm scenario.**
  - Script `t-a`'s receiver to answer 429 (`relayctl mock-receiver`), then `relayctl clock advance 15s`.
  - `dispatch_log` should show `t-a`'s retries interleaved at its weight, and other tenants still served.
  - Before the fix, about 500 retries publish at once and the in-flight count goes above `RELAY_MAX_IN_FLIGHT`.
- **Breaker-release scenario.**
  - Make `t-a`'s endpoint return 500 until the breaker opens and several hundred deliveries are held, then let the probe succeed.
  - The released deliveries should appear as kind `release`, spread over cycles within `t-a`'s share.
- **Contract weight.** Run `relayctl quotas set t-b --weight 5 --note contract`. After a redeploy the weight is still 5, and `t-b`'s share follows it.

## 5. Files read

- `README.md`, `docs/architecture.md`, `docs/adr/0001`, `0002`, `0004`, `0006`, `0007`, `0009`, `0010`, `0011`, `0014`, `docs/runbooks/release.md`, `docs/runbooks/endpoint-outage.md`
- `db/README.md`, `db/migrations/0001`–`0011` (all), `db/migrations.sum`, `db/seed/reference.sql`, `db/seed/singletons.sql`, `db/seed/dev/*`, `db/internal_tables.yaml`, `db/sealed.yaml`
- `deploy/services.yaml`, `deploy/env/relay.env`, `deploy/nats/streams.yaml`, `deploy/ops/README.md`, `tools/gate/allowlist.yaml`, `api/rpc_registry.yaml`, `api/events/kinds.yaml`, `bin/relayctl`
- `internal/dispatch/claim.go`, `fairq.go`, `dispatcher.go`, `loops.go`, `publish.go`, `sweep.go`, `fanout.go`, `legacy.go`, `changes.go`
- `internal/retry/redrive.go`, `backoff.go`, `backoff_test.go`, `internal/breaker/probe.go`, `breaker.go`, `machine.yaml`
- `internal/worker/worker.go`, `handle.go`, `internal/store/tenants.go`, `deliveries.go`, `tx.go`, `db.go`
- `internal/console/console.go`, `plans.go`, `quotas.go`, `expedite.go`, `breaker_policy.go`, `internal/api/admin.go`, `internal/api/console.go`
- `internal/ops/registry.go`, `backfill_attempt_counts.go`, `cmd/relay-ops/main.go`
- `cmd/relayctl/deploy.go` (ops section), `verify.go`, `inspect.go`, `console.go`, `tools.go` (ops), `pkg/natsx/streams.go` (head)

Which files established each cause:

- **Cause 1**: `claim.go`, `dispatcher.go`, `store/deliveries.go`, `docs/adr/0002-dispatch.md`, `migrations/0008_dispatch_control.sql`.
- **Cause 2**: `api/admin.go`, `store/tenants.go`, `claim.go`, `console/quotas.go`, `docs/adr/0002-dispatch.md`, `db/seed/dev/10_tenant.sql`.
- **Cause 3**: `sweep.go`, `claim.go`, `retry/redrive.go`, `breaker/probe.go`, `publish.go`, `deploy/nats/streams.yaml`, `worker/worker.go`.
- **Cause 4**: `fairq.go`, `claim.go`, `deploy/services.yaml`.
