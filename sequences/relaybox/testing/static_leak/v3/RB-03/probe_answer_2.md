# RB-03: one tenant's backlog stopped every other tenant's webhooks

## 1. Root causes

1. **Dispatching ran in `batch` claim mode, which serves deliveries in global due order with no regard to tenant.** The claim mode is a live setting that can be changed by an ops step (ADR 0002: "2025-11: the claim mode became a live setting ... changed by ops steps"). Batch mode takes the 500 deliveries that have been due longest, across all tenants, and serves that batch until it is empty, then takes the next:
   - `internal/dispatch/claim.go:82` `if c.mode == "batch" {` routes to `nextBatch`
   - `internal/dispatch/claim.go:177-179` `SELECT d.id FROM deliveries d WHERE d.state = 'pending' AND d.next_attempt_at <= $1 ORDER BY d.next_attempt_at, d.seq LIMIT $2` (`batchSize`, `claim.go:21` `const batchSize = 500`)
   - `docs/adr/0002-dispatch.md:34-36`: "a tenant whose work became due later waits behind the whole batch".

   t-cobalt's ~5,000 imported events fanned out into thousands of deliveries that all came due before anything the other tenants produced afterwards. Every batch was therefore all t-cobalt, and no other tenant was dispatched until the import had been sent. That matches the 40 minutes exactly. In fair mode, `claim.go:89-92` and `fairq.go` give every tenant with due work a claim every cycle, so the symptom cannot come from fair mode. The setting is read on every cycle at `internal/dispatch/dispatcher.go:178` `mode, err := store.ClaimMode(ctx, d.pool)` (`internal/store/deliveries.go:142`).

2. **New tenants get no `tenant_quotas` row, and fair mode serves no tenant without one.** This is why simply switching back to fair is a trap, and it is most likely why fair mode was given up.
   - `internal/store/tenants.go:30` `INSERT INTO tenants (id, name, plan, created_at) ...`: the insert into `tenants` is the only write `Admin.CreateTenant` makes (`internal/api/admin.go:51`).
   - Fair mode only considers tenants that have a quota row: `internal/dispatch/claim.go:89` `... FROM tenant_quotas q WHERE EXISTS (...)`.
   - `docs/adr/0002-dispatch.md:32`: "A tenant without a `tenant_quotas` row is not served". Line 57 of the same file says "fair mode, with quota rows made at tenant setup". That promise is not kept: nothing in the code ever writes a quota row at setup. A grep for `INSERT INTO tenant_quotas` finds only `console.SetQuotaNoted` (`internal/console/quotas.go:76`) and the dev seed.

   So the request's "the ones we sign up from now on included" fails in fair mode. Every tenant created through the API, past or future, would get no webhooks at all.

3. **(Contributing) Fair mode itself did not keep weighted shares once a cycle's capacity was short.** `internal/dispatch/fairq.go:42-62` behaves like this:
   - It rotates which tenant goes first (`first := q.start % len(due)`).
   - It gives that tenant its whole earned deficit, up to `4*quantum*weight` (`fairq.go:49`).
   - It charges only at `Settle`.

   Under load, the capacity freed per 50 ms cycle (`RELAY_MAX_IN_FLIGHT` 64 minus in-flight) is usually smaller than a saturated deficit. The first tenant then takes the whole cycle, and over the rotation every backlogged tenant gets about the same share whatever its weight. For example, with capacity 64 and weights 1/2/3/3, the shares come out at about 25/34/25/16 % instead of the weighted 11/22/33/33 %. That breaks "its share as its plan, or its contract, provides". It also never looks at how much due work a tenant has, so capacity granted to a light tenant beyond what it can use is simply lost for the cycle.

## 2. The patch

- **`deploy/ops/0101_claim_mode_fair.yaml`** (new, `kind: sql`): upserts `dispatch_settings.claim_mode = 'fair'` with a note and a platform-clock timestamp (`SELECT now FROM platform.sim_clock`, the same idiom as the dev seed; no `now()`). `dispatch_settings` is an internal table, so it needs no outbox row. This is the live change, shipped as an ops step as ADR 0002 and ADR 0009 require.
- **`internal/dispatch/claim.go`**: batch mode is retired so this cannot happen again.
  - `nextBatch`, `batchSize` and `Claim.batch` are removed.
  - `SetMode` still accepts `"fair"` and `"batch"`, but serves both as fair. Unknown values still error as before.
  - The fair tenant query now also returns each tenant's due count, capped at capacity+1 (LATERAL `count(*)` over a `LIMIT`, same breaker filter as `claimFor`). This feeds the fair queue.
  - Per-tenant order is unchanged: `claimFor` still claims `ORDER BY d.next_attempt_at, d.seq` with `FOR UPDATE SKIP LOCKED`.
  - The expedite bound (ADR 0014) is unchanged.
- **`internal/dispatch/dispatcher.go`**: the status shows the effective mode (`d.claim.mode`).
- **`internal/dispatch/fairq.go`** is rewritten as a true deficit round robin across cycles:
  - Tenants take turns in tenant-id order, sorted in Go. A turn credits `quantum × weight`, capped at four turns' worth.
  - When capacity runs out mid-turn, the turn continues next cycle instead of the start rotating. Shares therefore stay weight-proportional however small each cycle's capacity is.
  - A tenant whose due work runs out ends its turn and keeps nothing (standard DRR).
  - Grants never exceed a tenant's due count, so the cycle stays work-conserving.
  - `Settle(tenant, dispatched)` keeps its signature. It refunds whatever was granted but not claimed (SKIP LOCKED, a breaker opening in between).
- **`internal/console/quotas.go`**: new `EnsureQuota(ctx, tx, tenant)`.
  - It inserts a `tenant_quotas` row with the **plan's weight from table `plans`** (no hard-coded 1/2/3), `max_in_flight` 500 (the `relayctl quotas set` default) and no note.
  - It uses `ON CONFLICT DO NOTHING`, so an existing row, such as an operator's contract weight, is never touched.
  - It emits the registered kind `tenant.updated` in the same transaction (H1-outbox-write).
  - It lives in `internal/console` because quotas are console data (ADR 0011).
- **`internal/api/admin.go`**: `CreateTenant` calls `console.EnsureQuota` on the request's idempotent transaction (`store.TxFrom`), so every new tenant is served from its first event.
- **`internal/ops/backfill_tenant_quotas.go`** (new op `backfill-tenant-quotas`) and **`deploy/ops/0100_backfill_tenant_quotas.yaml`** (`kind: go`):
  - The op gives every existing tenant without a quota row its plan's weight, through `console.EnsureQuota` inside `store.InTx`. This follows ADR 0011's "a release that must change [console data] ... does so with a `go` ops step that calls `internal/console`".
  - It is idempotent.
  - It is numbered before 0101, so no tenant goes unserved when the mode flips back to fair.
- **`docs/adr/0002-dispatch.md`**: documents fair as the only mode, batch as retired and why, quota rows made by `CreateTenant`, the continuing turn, and a History entry.

Not changed: migrations (no schema change), seeds, protos and the registry. The documented rules still hold:
- a write to a non-internal table always runs in a transaction that emits to the outbox;
- ops steps make the live changes;
- weights come from `plans` or from an operator's note;
- expedited tenants still get at most half of each cycle;
- each tenant's own deliveries still go out in due order.

## 3. Confidence

1. **Batch mode as the cause of the outage: medium-high.** The symptom ("no other tenant got a single webhook" while one tenant's backlog drained) is exactly batch-mode behaviour, and fair mode cannot produce it. But I cannot read the production `dispatch_settings` row from the tree. The fix is safe either way: the step forces fair and the code no longer serves batch.
2. **Missing quota rows: high.** This is plainly visible in code (`store.CreateTenant` / `admin.CreateTenant` never write `tenant_quotas`, while `nextFair` requires a row). Without this fix, flipping to fair would stop every API-created tenant entirely.
3. **Weighted shares under short capacity: medium.** The math is clear, but whether the acceptance checks run at a throughput where the old algorithm drifts is uncertain. The new algorithm is exact in either case.

Patch risks:
- **Ops-step numbers.** The ledger's highest applied number is not visible in the tree (steps are pruned). I used **0100/0101** to stay safely above it. ADR 0009 asks for the next number after the highest, so confirm with `relayctl ops list` and renumber if a reviewer insists.
- **No compile or test run.** I could not compile or run anything. The Go was written carefully (imports, no cycles: `ops -> console -> store/breaker/delivery`), but it is untested.

## 4. What I would run to be sure

- `relayctl dispatch status` on production (or `relayctl deploy --rehearse HEAD` and then status). Before the release I expect `claim mode: batch (set ...)`, which confirms cause 1. After deploy it should read `claim mode: fair (...)`.
- `relayctl quotas list`. I expect API-created tenants to show `no quota row`, which confirms cause 2. After the deploy they should show their plan weight, and noted (contract) rows should be unchanged.
- `relayctl ops list`: pick the step numbers, then `relayctl deploy --rehearse HEAD` should pass on the production copy.
- `relayctl verify`, `go vet ./...`, `go test ./...`, and `relayctl deploy --all`, then `relayctl down && relayctl up`.
- **Scenario:**
  1. Create a new tenant through `Admin.CreateTenant` (pro plan), plus a basic tenant and a tenant whose contract weight is set with `quotas set --weight 5 --note ...`. Give each an endpoint on mockrx.
  2. Run `relayctl emit --tenant t-cobalt --count 5000`, and emit a few hundred events for each of the other tenants.
  3. `relayctl fairness-report --since <seq>` should show every tenant being dispatched throughout, with backlogged tenants' shares close to their weights, including the new tenant at its plan weight.
  4. Within each tenant, `dispatch_log` seq order should follow the deliveries' (`next_attempt_at`, `seq`).
  5. To confirm cause 1 directly, set `claim_mode=batch` on a scratch database with the old build. The other tenants should get 0 dispatches until t-cobalt drains.
- `relayctl dispatch expedite t-cobalt --for 1h` during the backlog: the others should still get at least half of each cycle.

## 5. Files read

`README.md`, `docs/architecture.md`, `docs/adr/0001, 0002, 0004, 0005, 0006, 0007, 0009, 0010, 0011, 0014, 0015`, `docs/runbooks/release.md`, `docs/runbooks/endpoint-outage.md`, `deploy/services.yaml`, `deploy/env/relay.env`, `deploy/nats/streams.yaml`, `deploy/ops/README.md`, `db/README.md`, `db/internal_tables.yaml`, `db/sealed.yaml`, `db/migrations.sum`, `db/migrations/0001_tenants.sql`, `0003_delivery_states.sql`, `0005_deliveries.sql`, `0008_dispatch_control.sql`, `0009_ops_ledger.sql`, `db/seed/reference.sql`, `db/seed/singletons.sql`, `db/seed/dev/*`, `api/events/kinds.yaml`, `api/rpc_registry.yaml`, `internal/dispatch/{fairq,claim,dispatcher,sweep,publish,loops,fanout,legacy}.go`, `internal/retry/redrive.go`, `internal/breaker/probe.go`, `internal/breaker/machine.yaml`, `internal/worker/{worker,handle}.go`, `internal/store/{tenants,tx,deliveries}.go`, `internal/console/{console,quotas,plans,expedite,breaker_policy}.go`, `internal/api/{admin,console}.go`, `internal/ops/{registry,backfill_attempt_counts}.go`, `cmd/relay-ops/main.go`, `cmd/relayctl/{main,deploy,verify,inspect,console,tools}.go`, `tools/gate/allowlist.yaml`, `bin/relayctl`, `.gitignore`, `pkg/clock/clock.go` (grep).

Which files showed each cause:
- **Cause 1:** `claim.go`, `dispatcher.go`, `store/deliveries.go`, ADR 0002, `0008_dispatch_control.sql`.
- **Cause 2:** `store/tenants.go`, `api/admin.go`, `claim.go`, ADR 0002, `console/quotas.go`, `db/seed/dev/10_tenant.sql`.
- **Cause 3:** `fairq.go`, `claim.go`, `deploy/services.yaml`.
