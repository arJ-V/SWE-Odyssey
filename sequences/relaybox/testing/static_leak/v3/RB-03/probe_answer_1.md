# RB-03: one tenant's backlog stops every other tenant's webhooks

## 1. Root causes

1. **Dispatching runs in `batch` mode, which hands out deliveries in global due order, whatever the tenant.**
   The claim mode is a live database setting, not code. The tree cannot show the value, but batch mode's own documented behaviour matches the incident exactly:
   - `internal/dispatch/claim.go:32-33`: "`batch  one batch of the 500 deliveries that have been due longest, read without locks and / served until it is empty, then the next batch.`"
   - `internal/dispatch/claim.go:177-179`: `SELECT d.id FROM deliveries d WHERE d.state = 'pending' AND d.next_attempt_at <= $1 ORDER BY d.next_attempt_at, d.seq LIMIT $2` has no tenant term. When t-cobalt's ~5,000 deliveries come due first, every batch of 500 is all t-cobalt, and nobody else is served until its backlog is gone.
   - `docs/adr/0002-dispatch.md:34-35`: "a tenant whose work became due later waits behind the whole batch".
   - The mode is read on every send cycle (`internal/dispatch/dispatcher.go:178` `mode, err := store.ClaimMode(ctx, d.pool)`) from `dispatch_settings` (`internal/store/deliveries.go:142`), and is "changed by ops steps" (ADR 0002 History, line 58). Those steps were pruned from the tree, so production's row is not visible here.
   - Nothing stops it from being set again: `claim.go:46` `case "fair", "batch":`.

2. **New tenants get no `tenant_quotas` row, and fair mode never serves a tenant without one.**
   - `internal/store/tenants.go:30` (`INSERT INTO tenants ...`) is the whole of tenant creation. `internal/api/admin.go:51` calls only that.
   - Yet `docs/adr/0002-dispatch.md:28` says the weight is "set from its plan's weight ... at setup", and History line 57 says "quota rows made at tenant setup".
   - Fair mode only considers tenants that have a row: `claim.go:89` `SELECT q.tenant_id, q.weight, ... FROM tenant_quotas q WHERE EXISTS (...)`. ADR 0002:32 confirms "A tenant without a `tenant_quotas` row is not served."
   - So "the ones we sign up from now on" would get nothing even in fair mode. This is also the likely reason someone moved production to batch mode, which ignores quotas.

3. **Tenants already created that way still have no quota row.**
   - The only writer of `tenant_quotas` is `internal/console/quotas.go:76` (`SetQuotaNoted`), an operator action.
   - Every tenant signed up through `Admin.CreateTenant` since the regression has no row (`relayctl quotas list` prints "no quota row", `cmd/relayctl/console.go:117`).
   - These tenants would starve the moment fair mode is switched back on.

4. **Fair mode gives up weighted shares whenever the dispatcher's in-flight capacity is the limit, which is always the case during a backlog.**
   - `internal/dispatch/fairq.go:42-43`: `first := q.start % len(due)` / `q.start++` rotates which tenant goes first each cycle.
   - `fairq.go:48-56`: each visited tenant takes `n := earned` capped only by `left`, with `earned` up to `4 * quantum * t.Weight` (line 49).
   - Capacity per cycle is `c.maxInFlight - inFlight` (`claim.go:78`, 64 per process). During a backlog only the few slots the workers just freed are available, so the first tenant in the rotation takes all of them.
   - Every tenant's earned allowance sits at its cap (40 or more), well above a few slots. Shares therefore become one turn per tenant per cycle, equal for all, not by weight.
   - A tenant on a heavier plan or contract (for example pro 2, enterprise 3, or a contract weight with a note) gets no more than a basic tenant, so "its share as its plan, or its contract, provides" fails even in fair mode.

Things I ruled out:
- Fan-out: `fanout.go:30-32` takes 500 outbox rows per batch and loops until the outbox is empty, so it is not a bottleneck.
- Per-tenant ordering: `claim.go:169/172` `ORDER BY d.next_attempt_at, d.seq` and `ORDER BY g.ord, x.next_attempt_at, x.seq` are already correct and are kept.
- The expedite bound (ADR 0014) is consistent with its ADR and is unchanged.

## 2. The patch

**`internal/dispatch/fairq.go`** (rewritten): proper weighted deficit round robin.
- Tenants take turns in tenant-id order. The order is sorted in Go, so it doesn't depend on DB collation.
- Each cycle starts where the last one stopped (`next`). A turn is `quantum × weight`.
- A turn that capacity cuts short continues first in the next cycle.
- A turn ends when it is used up, or when the tenant dispatched less than it was granted (nothing more to send). An unused turn is not banked, which matches ADR 0002's "never consumes a fairness quantum".
- Result: shares follow weights however small each cycle's capacity is, and a backlogged tenant delays anyone else by at most one turn of each.
- `Plan` and `Settle` keep their signatures, so `nextFair` and the expedite path are unchanged.

**`internal/dispatch/fairq_test.go`** (new):
- Weighted shares under tight capacity: with weights 3:1:1, capacity 5 per cycle and 500 cycles, the result is exactly 1500/500/500.
- Ample capacity: each tenant gets its full turn every cycle.
- A turn ends when the tenant runs dry, and the rotation resumes after the last tenant served.

**`internal/dispatch/claim.go`**: batch mode retired, so a future ops step cannot bring the incident back.
- Removed `batchSize`, the `batch` field and `nextBatch`. `Next` always calls `nextFair`.
- `SetMode` still reads the live setting. It still accepts the value `batch`, but runs fair, so an old row cannot halt dispatching. Any other value is still an error, as before.
- Comments updated.

**`internal/dispatch/dispatcher.go`**: the status file records the mode actually in effect (`d.claim.mode`).

**`internal/console/quotas.go`**: new `QuotaFromPlan(ctx, tx, tenant)` and `DefaultMaxInFlight = 500` (the same default as `relayctl quotas set`).
- It inserts the tenant's quota row with its plan's weight from table `plans`, never a hard-coded map, so plans added later work too.
- `ON CONFLICT DO NOTHING`, so an existing row keeps its contract weight, note and expedite lane.
- When it writes a row, it emits `tenant.updated` in the same transaction (ADR 0001/0011; the kind is already registered).

**`internal/api/admin.go`**: `CreateTenant` calls `console.QuotaFromPlan` inside the request's idempotent transaction (`store.TxFrom`). Every new tenant is served from the moment it exists, at its plan's weight.

**`internal/ops/backfill_tenant_quotas.go`** (new, registered as `backfill-tenant-quotas`):
- A `go` op that gives every tenant without a row its plan's quota.
- Each row is written through `console.QuotaFromPlan` in its own `store.InTx`, so it is audited.
- Idempotent. Existing rows are untouched.

**`deploy/ops/0500_backfill_tenant_quotas.yaml`** (kind `go`) and **`deploy/ops/0501_claim_mode_fair.yaml`** (kind `sql`):
- 0500 runs the backfill.
- 0501 then upserts `dispatch_settings.claim_mode = 'fair'`, with a note and `changed_at` from `platform.sim_clock`. `dispatch_settings` is an internal table, so plain SQL is allowed.
- The order is deliberate: quotas first, then fair mode.
- These are ops steps, not a migration or seed: migrations must not write rows, and live settings and console data change only through ops steps (db/README, ADR 0009, ADR 0011).

**`docs/adr/0002-dispatch.md`**: describes the turn-based weighted round robin, quota rows made by `Admin.CreateTenant`, batch mode retired, and a History entry naming steps 0500 and 0501.

No proto, migration, stream or allowlist change.

## 3. Confidence

- **Cause 1 (production in batch mode): medium.**
  - For: it is the only mechanism in the tree that yields "no other tenant got a single webhook for 40 minutes", and the ADR documents exactly that failure.
  - Against: the actual `dispatch_settings` row is not visible from the tree. The fix holds either way: step 0501 forces `fair`, and the code no longer has a batch path.
- **Cause 2 (CreateTenant makes no quota row): high.** It is plain from `store/tenants.go:28-38` and `api/admin.go:31-60` against ADR 0002:28/32/57.
- **Cause 3 (existing tenants without rows): medium.** It follows from cause 2, but how many such tenants production has is not visible here.
- **Cause 4 (weights lost under capacity pressure): medium-high.** The code analysis is clear, with 64 in-flight slots and 8 worker goroutines. How much it matters depends on worker latency in the test environment.
- **Patch-level risks:**
  - The ops-step numbers 0500 and 0501 must be above the production ledger's highest applied step. I could not see the ledger, so I chose high numbers. If `relayctl ops list` shows a higher number, rename both files to the next free numbers.
  - I could not compile or run anything. The Go was checked by hand for compile errors and gofmt layout.

## 4. What I would run to be sure

- **Before changing anything:**
  - `bin/relayctl dispatch status`: expect `claim mode: batch (set ...)`, which confirms cause 1.
  - `bin/relayctl quotas list`: expect tenants with "no quota row", which confirms cause 3.
  - `bin/relayctl ops list`: gives the highest applied step, which confirms 0500 is free.
- **Static checks:** `go test ./internal/dispatch/...`, then `go test ./...`, `bin/relayctl verify` (gate H1/H5/C4/C9) and `bin/relayctl deploy --rehearse HEAD` (an upgrade from the production snapshot). All must pass, and the rehearsal must log both ops steps applied.
- **Deploy:** `bin/relayctl deploy --all && bin/relayctl down && bin/relayctl up`. Expect:
  - `dispatch status` shows `claim mode: fair`;
  - `quotas list` shows no "no quota row" lines;
  - `quotas history <tenant>` shows a `tenant.updated` entry with `from_plan` for the backfilled tenants;
  - contract tenants keep their weight and note.
- **New tenant:** `Admin.CreateTenant` with plan `pro`, then `relayctl quotas list`. Expect the tenant at weight 2 right away.
- **Repeat the incident:**
  1. Note `fairness-report`'s next `--since` value.
  2. Ingest about 5,000 events for one tenant, plus a steady trickle for several others (including the new tenant and a contract-weight tenant), all pointed at `relay-mockrx` (optionally scripted to answer slowly, so in-flight capacity binds).
  3. `relayctl fairness-report --since <seq>` during the backlog should show every other tenant with dispatches, and each saturated tenant's share in proportion to its weight.
  4. `dispatch_log` per tenant, ordered by `seq`, should follow each tenant's `next_attempt_at, seq` order. Under the old code with batch mode, the other tenants show zero dispatches until the backlog drains. With fair mode but the old `fairq.go`, saturated tenants' shares come out roughly equal rather than weighted.

## 5. Files read

- **Docs and the ADRs:** README.md, docs/architecture.md, docs/adr/0001, 0002, 0009, 0010, 0011, 0014, docs/runbooks/release.md, docs/runbooks/retire-a-path.md
- **db:** db/README.md, db/internal_tables.yaml, db/sealed.yaml, db/migrations.sum, db/migrations/0001-0011, db/seed/reference.sql, db/seed/singletons.sql, db/seed/dev/*
- **deploy:** deploy/ops/README.md, deploy/services.yaml, deploy/env/relay.env, deploy/nats/streams.yaml, deploy/nats/streams.lock
- **dispatch:** internal/dispatch/fairq.go, claim.go, loops.go, dispatcher.go, publish.go, sweep.go, fanout.go, legacy.go, changes.go
- **retry, worker, store:** internal/retry/redrive.go, internal/worker/worker.go, internal/worker/handle.go, internal/store/tenants.go, db.go, tx.go (first 80 lines), deliveries.go (lines 120-172)
- **api and console:** internal/api/admin.go, internal/api/console.go, internal/console/console.go (first 40 lines), quotas.go, plans.go, expedite.go, breaker_policy.go (imports)
- **ops:** internal/ops/registry.go, backfill_attempt_counts.go, cmd/relay-ops/main.go
- **relayctl and the rest:** cmd/relayctl/verify.go, deploy.go (ops, seed and target sections), inspect.go (dispatch status, fairness-report), console.go (quotas), main.go (openDB); api/events/kinds.yaml, api/rpc_registry.yaml (grep), tools/gate/allowlist.yaml, pkg/natsx/streams.go, pkg/clock/clock.go (Pace)

Which files established each cause:
- **Cause 1:** claim.go, dispatcher.go, store/deliveries.go, ADR 0002.
- **Cause 2:** store/tenants.go, api/admin.go, claim.go:89, ADR 0002.
- **Cause 3:** console/quotas.go, relayctl console.go, ADR 0011, ops/registry.go, deploy.go (ops ledger).
- **Cause 4:** fairq.go, claim.go:73-156, dispatcher.go (capacity and quantum defaults), services.yaml (in-flight 64, 2×4 worker goroutines), worker.go.
