# RB-03 probe answer: one tenant's import starves every other tenant

## 1. Root causes

### Cause 1: production still dispatches in `batch` mode, a stopgap from 2025-11 that was never undone

- `deploy/ops/0001_claim_mode_batch.yaml:6`
  `VALUES ('claim_mode', 'batch', 'stopgap during the 2025-11 latency incident', (SELECT c.now FROM platform.sim_clock c))`
- `internal/dispatch/dispatcher.go:178-182`: the send loop reads `store.ClaimMode` and calls `d.claim.SetMode(mode)` before every claim, so the live row decides the mode.
- `internal/dispatch/claim.go:21` `const batchSize = 500`. At `claim.go:141-143` the batch claim is `SELECT d.id FROM deliveries d WHERE d.state = 'pending' AND d.next_attempt_at <= $1 ORDER BY d.next_attempt_at, d.seq LIMIT $2`. This is one global queue with no tenant in it. `claim.go:164-165` then serves the cached batch until it is empty, and only after that reads the next one.
- `internal/dispatch/fanout.go:55` sets `'pending', 1, $2` (`next_attempt_at` = platform `now`). The platform clock moves only when someone advances it (ADR 0007), so t-cobalt's roughly 5,000 import deliveries share one `next_attempt_at` and have lower `seq` than any delivery made after them. In batch mode they fill ten batches in a row, and every other tenant's newer delivery waits behind all of them. That is the 40-minute blackout.
- `docs/adr/0002-dispatch.md` says the same thing. Batch mode: "a tenant whose work became due later waits behind the whole batch". History: "made us switch to `batch` as a stopgap. The index was fixed the same week ... we switch back to `fair` once every tenant has its quota row." The index it mentions is present: `db/migrations/0005_deliveries.sql:23` `CREATE INDEX deliveries_pending ON deliveries (tenant_id, next_attempt_at, seq) WHERE state = 'pending';`.

### Cause 2: some tenants have no `tenant_quotas` row, and fair mode never serves a tenant without one (this is what blocks switching back)

- `internal/dispatch/claim.go:89-92`: `SELECT q.tenant_id, q.weight FROM tenant_quotas q WHERE EXISTS (...) ORDER BY q.tenant_id`. Only tenants that have a quota row can get a grant. ADR 0002 says: "A tenant without a `tenant_quotas` row is not served."
- `db/seed/01_tenants.sql:7` `('t-delta', 'Delta Orchard Market', 'basic', ...)` and `:9` `('t-fjord', 'Fjordline Creative', 'pro', ...)` are tenants, but the quota insert at `:13-18` only covers `t-aurora, t-birch, t-cobalt, t-ember, t-billing`. Both tenants have live traffic (`db/seed/05_history.sql:20,22`).
- So writing `claim_mode = fair` by itself would replace "everyone starves behind t-cobalt for 40 minutes" with "t-delta and t-fjord never get a webhook again". On production the set of tenants without a row is unknown ("Not every tenant had its quota row by then"), so the fix must be a data step that works on any system, not a seed edit.

### Cause 3: tenants created from now on get no quota row

- `internal/store/tenants.go:26` `INSERT INTO tenants (id, name, plan, created_at) VALUES ($1, $2, $3, $4)` is the only write in `store.CreateTenant`. Nothing writes `tenant_quotas`. `internal/api/admin.go:51` calls only this. `grep` finds no other writer of `tenant_quotas` except the dev seed.
- Once fair mode is back, every tenant created through `Admin.CreateTenant` would be invisible to the fair claim, which goes against "the ones created from now on" in the request. The plan-to-weight rule (basic 1, pro 2, enterprise 3, internal 1) appears only in ADR 0002 and in a seed comment (`db/seed/01_tenants.sql:2`). No code has it.

### Cause 4 (secondary, medium/low): under a saturated in-flight cap, the fair queue's shares tend toward equal, not plan-weighted

- `internal/dispatch/fairq.go:47-58`: every cycle each active tenant earns `quantum*weight` whether or not it was served, up to a cap of `4*quantum*weight`. Then `n := earned; if n > left { n = left }`, walking from a start position that rotates by one each cycle (`fairq.go:41-42`).
- With `RELAY_MAX_IN_FLIGHT=64` and `RELAY_FAIR_QUANTUM=10` (`deploy/services.yaml:14,16`), when free capacity per 50 ms cycle is small (slow receivers), every deficit sits at its cap, and whichever tenant is first that cycle takes all the free capacity. Over many cycles each tenant ends up with about the same share whatever its weight. When capacity per cycle is at least the sum of the earned amounts, shares are weighted correctly. This does not cause the outage, but it can break "its share by its plan" under load.

### Cause 5 (secondary, low; out of the import scenario): due retries skip the fair claim and the per-process cap

- `internal/dispatch/sweep.go:16` `d.claim.DueRetries(ctx, d.pool, clock.Now(), 500)` takes up to 500 retries in global due order. `internal/retry/redrive.go:39` `hand.PublishDirect(ctx, ids, "retry")`, and `internal/dispatch/publish.go:79-83` marks them `in_flight` without checking `RELAY_MAX_IN_FLIGHT` and without settling the fair deficit.
- If a flooding tenant's endpoint fails, its retries go out ahead of other tenants and are not counted against its share. This is documented behaviour (ADR 0010: the sweep "sends due retries"), so I would only change it if tests or the fairness report show it matters.

## 2. Patch plan

1. **`internal/store/tenants.go`**
   - Add the plan-to-weight mapping in one place:
     ```go
     // PlanWeight is a plan's dispatch weight (ADR 0002).
     func PlanWeight(plan string) (int, bool) // basic 1, pro 2, enterprise 3, internal 1
     const DefaultTenantMaxInFlight = 500 // what every seeded tenant has
     ```
   - In `CreateTenant`, after the `tenants` insert and in the same `tx`:
     ```go
     w, ok := PlanWeight(t.Plan); if !ok { return Tenant{}, fmt.Errorf("plan %q has no weight", t.Plan) }
     _, err = tx.Exec(ctx, `INSERT INTO tenant_quotas (tenant_id, weight, max_in_flight, updated_at) VALUES ($1, $2, $3, $4)`,
         t.ID, w, DefaultTenantMaxInFlight, t.CreatedAt)
     ```
     The function already emits `tenant.created` in the same transaction, so H1-outbox-write is satisfied (`tenant_quotas` is not internal). The time comes from `clock.Now()`, never SQL `now()` (C1). Optionally add `"weight"` to the emitted `Data`.

2. **`internal/ops/backfill_tenant_quotas.go`** (new `go` op; optional but preferred over raw SQL so the change gets outbox and audit rows)
   - `Register("backfill-tenant-quotas", ...)`.
   - For each tenant `LEFT JOIN tenant_quotas` with no row, inside `store.InTx`: `INSERT INTO tenant_quotas ... ON CONFLICT (tenant_id) DO NOTHING` with `store.PlanWeight(plan)` and `max_in_flight` 500, `updated_at = clock.Now()`, then `tx.Emit(ctx, "tenant.updated", store.Change{Tenant: id, Aggregate: "tenant", ID: id, Data: {"weight": w}})`. The kind `tenant.updated` is already registered: "A tenant's plan or quota changed".
   - The op must be idempotent and must not overwrite existing rows.
   - Optionally, correct existing rows whose weight differs from the plan, also emitting `tenant.updated`. Only do this if the operators confirm there are no negotiated weights.
   - SQL-only alternative: a `kind: sql` step with `INSERT INTO tenant_quotas (tenant_id, weight, max_in_flight, updated_at) SELECT t.id, CASE t.plan WHEN 'enterprise' THEN 3 WHEN 'pro' THEN 2 ELSE 1 END, 500, c.now FROM tenants t CROSS JOIN platform.sim_clock c WHERE NOT EXISTS (SELECT 1 FROM tenant_quotas q WHERE q.tenant_id = t.id) ON CONFLICT DO NOTHING`. It can add a matching `outbox_events` insert through a CTE. It must not use `now()` (C1 also checks ops SQL).

3. **`deploy/ops/0003_backfill_tenant_quotas.yaml`** (new)
   ```yaml
   # Every tenant gets its tenant_quotas row from its plan (ADR 0002) before fair mode returns.
   kind: go
   op: backfill-tenant-quotas
   description: Give every tenant without a tenant_quotas row its plan's weight.
   ```

4. **`deploy/ops/0004_claim_mode_fair.yaml`** (new; runs after 0003 because steps apply in number order)
   ```yaml
   # End of the 2025-11 stopgap (ADR 0002, History): back to fair now every tenant has a quota row.
   kind: sql
   sql: |
     INSERT INTO dispatch_settings (name, value, note, changed_at)
     VALUES ('claim_mode', 'fair', 'end of the 2025-11 batch stopgap; every tenant has its quota row', (SELECT c.now FROM platform.sim_clock c))
     ON CONFLICT (name) DO UPDATE SET value = EXCLUDED.value, note = EXCLUDED.note, changed_at = EXCLUDED.changed_at
   description: Dispatch in fair mode again.
   ```
   - Do **not** edit or delete `0001_claim_mode_batch.yaml`. It is applied, recorded in `ops_applied`, and still applied once on fresh systems before 0004. Do not change the default in `store.ClaimMode`, and make no change by hand. The dispatchers pick the mode up live, with no restart needed for the switch. They do need a restart for the new `CreateTenant` binary.
   - Optional safety: 0004's SQL can fail the step if any tenant still has no quota row, for example a `DO $$ ... RAISE EXCEPTION ... $$` block. That keeps fair mode from ever silently dropping a tenant.

5. **`db/seed/01_tenants.sql`** (dev data, for consistency): add `('t-delta', 1, 500, '2025-09-08T09:45:00Z')` and `('t-fjord', 2, 500, '2025-11-30T16:05:00Z')`. The ops step covers this anyway, because seeds run before ops.

6. **`internal/dispatch/fairq.go`** (cause 4, recommended):
   - Make it real deficit round robin. Keep a persistent cursor across cycles and resume at the tenant where capacity ran out last cycle, instead of rotating by one. Add `quantum*weight` only when the cursor visits a tenant, not to every tenant every cycle. A tenant whose grant was cut by capacity keeps its remaining deficit, and the cursor stays on it.
   - An alternative with the same effect: split each cycle's `capacity` in proportion to the weights of the active tenants, carrying fractional remainders in `deficit`.
   - Keep `Settle` charging only what was actually claimed, so skipped or blocked deliveries never consume a quantum (ADR 0002).
   - The per-tenant claim SQL (`claim.go:114-125`, `ORDER BY d.next_attempt_at, d.seq ... FOR UPDATE OF d SKIP LOCKED`) already keeps each tenant's due order. Leave it unchanged.

7. **Retries (cause 5)**: no change unless it is shown to matter. If it is changed, route due `scheduled` deliveries through `nextFair`. Selection stays in `claim.go` (H5-claim-path), the attempt is incremented on dispatch, and ADR 0002/0010 are updated to match.

8. **Docs**
   - `docs/adr/0002-dispatch.md` History: add "2026-12: every tenant got its quota row (ops step 0003) and `Admin.CreateTenant` writes it from the plan; back to `fair` (ops step 0004)."
   - Note under Fair dispatch that `CreateTenant` writes the row.
   - If cause 4 is fixed, align the fair-mode description and the `fairq.go` header comment.

No migration is needed: the schema has `tenant_quotas` and `dispatch_settings`. No proto, stream or services change is needed.

Ship it with:
```
relayctl verify
go test ./...
relayctl deploy --rehearse HEAD
relayctl deploy --all
relayctl down && relayctl up
```

## 3. Confidence

- **Cause 1: high.** The live batch step, the global `ORDER BY ... LIMIT 500` served to exhaustion, and the ADR's own description of the failure mode ("waits behind the whole batch") match the symptom exactly.
- **Cause 2: high.** The seed visibly omits t-delta and t-fjord from `tenant_quotas`, and the fair claim joins on that table. The ADR names it as the precondition for switching back.
- **Cause 3: high.** `CreateTenant` plainly writes only `tenants`.
- **Cause 4: medium.** The arithmetic is clear from `fairq.go`, but whether it shows up depends on receiver speed versus the 64-delivery cap. I could not measure it.
- **Cause 5: low** as a cause of this incident. It is documented behaviour and only matters when the flooding tenant's endpoint fails.

## 4. What I would run to be sure

- `relayctl dispatch status` on the live system. Expect `claim mode: batch (set ...: stopgap during the 2025-11 latency incident)`, which confirms cause 1. After the fix, expect `fair`.
- `relayctl ops list`. Expect 0000-0002 applied, and 0003/0004 after deploy.
- `SELECT t.id, t.plan FROM tenants t LEFT JOIN tenant_quotas q ON q.tenant_id = t.id WHERE q.tenant_id IS NULL;` Expect t-delta and t-fjord (cause 2), and empty after step 0003.
- Create a tenant (`Admin.CreateTenant`, plan pro), then `SELECT * FROM tenant_quotas WHERE tenant_id = 't-new'`. Expect no row before the fix (cause 3), and weight 2 after.
- Reproduce the incident:
  1. Note the dispatch log position with `relayctl fairness-report --since 0` (note the next seq).
  2. Ingest about 5,000 events for t-cobalt, then a few events for t-aurora, t-delta, t-fjord and the new tenant.
  3. Read `relayctl fairness-report --since <seq>` and the dispatch_log order. Before the fix, other tenants' first dispatch comes only after all of t-cobalt's. After the fix, each tenant is dispatched within the first cycles, shares track weights 3:2:2:1..., and within each tenant `dispatch_log.seq` order matches `(next_attempt_at, seq)` order of its deliveries.
- Cause 4: run the same flood with `relay-mockrx` scripted to answer slowly, so the 64-delivery cap is saturated. Compare SENT shares against WEIGHT in the fairness report. Roughly equal shares confirm the cause; shares proportional to weight refute it.
- Cause 5: script t-cobalt's endpoint to fail during the flood and look at the RETRY column and in-flight counts above 64.
- `relayctl verify` (H1-outbox-write for the new `tenant_quotas` writes, H1-kind-registry, C1-clock for the ops SQL, C9-ops for the new steps), `go test ./...`, and `relayctl deploy --rehearse HEAD` to prove 0003/0004 work as an upgrade on a system that already has 0001 applied.

## 5. Files read

`README.md`, `docs/architecture.md`, `docs/adr/0001-outbox-and-versioned-config.md`, `docs/adr/0002-dispatch.md`, `docs/adr/0004-circuit-breaker.md`, `docs/adr/0006-retry-schedule.md`, `docs/adr/0007-time.md`, `docs/adr/0009-ops-ledger-and-releases.md`, `docs/adr/0010-dispatcher-loops.md`, `docs/runbooks/release.md`, `db/README.md`, `db/internal_tables.yaml`, `db/sealed.yaml`, `db/migrations.sum`, `db/migrations/0001_tenants.sql`, `0003_delivery_states.sql`, `0004_events_outbox.sql`, `0005_deliveries.sql`, `0008_dispatch_control.sql`, `0009_ops_ledger.sql`, `db/seed/01_tenants.sql`, `db/seed/singletons.sql`, `db/seed/05_history.sql` (head), `deploy/ops/0000_backfill_attempt_counts.yaml`, `0001_claim_mode_batch.yaml`, `0002_rebuild_breakers.yaml`, `deploy/services.yaml`, `deploy/env/relay.env`, `deploy/nats/streams.yaml`, `api/events/kinds.yaml`, `api/relay/v1/admin.proto` (Tenant), `api/rpc_registry.yaml` (grep), `internal/dispatch/fairq.go`, `claim.go`, `dispatcher.go`, `publish.go`, `sweep.go`, `loops.go`, `fanout.go`, `legacy.go`, `internal/retry/redrive.go`, `backoff.go`, `internal/breaker/probe.go`, `internal/store/tenants.go`, `tx.go`, `deliveries.go` (ClaimMode, DispatchPaused), `internal/api/admin.go`, `internal/idem/idem.go` (head), `internal/ops/registry.go`, `backfill_attempt_counts.go`, `internal/worker/worker.go`, `cmd/relay-ops/main.go`, `cmd/relayctl/deploy.go` (seed/ops), `cmd/relayctl/inspect.go` (dispatch status, fairness-report), `tools/gate/gate.go`, `h1.go`, `h5.go`, `conventions.go`, `helpers.go` (inTransaction, sqlWrites), `allowlist.yaml`.

Which files told me each cause:
- **Cause 1:** `deploy/ops/0001_claim_mode_batch.yaml`, `internal/dispatch/claim.go`, `dispatcher.go`, `fanout.go`, `docs/adr/0002-dispatch.md`, `db/migrations/0005_deliveries.sql`
- **Cause 2:** `db/seed/01_tenants.sql`, `internal/dispatch/claim.go`, `docs/adr/0002-dispatch.md`, `db/seed/05_history.sql`
- **Cause 3:** `internal/store/tenants.go`, `internal/api/admin.go`, `db/migrations/0001_tenants.sql`
- **Cause 4:** `internal/dispatch/fairq.go`, `deploy/services.yaml`, `internal/dispatch/loops.go`
- **Cause 5:** `internal/dispatch/sweep.go`, `internal/retry/redrive.go`, `internal/dispatch/publish.go`, `docs/adr/0010-dispatcher-loops.md`
- **Release constraints:** `docs/adr/0009-ops-ledger-and-releases.md`, `cmd/relayctl/deploy.go`, `tools/gate/conventions.go`, `tools/gate/h1.go`, `db/README.md`
