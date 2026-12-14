# RB-03: t-cobalt's import starves every other tenant

Summary: the incident fits dispatching in **batch** claim mode, which the live system appears to run
in. Batch mode serves deliveries globally, longest due first, so 5,000 cobalt events (x 10 cobalt
subscriptions = ~50,000 deliveries) became a wall that every later delivery waited behind. Switching
to the documented **fair** mode is necessary but not sufficient. Three defects would still break
"every tenant gets its share by its plan": two tenants have no quota row, new tenants never get one,
and the fair queue does not honor weights when capacity is tight.

## 1. Root causes

### Cause 1: the live claim mode is (almost certainly) `batch`, a global FIFO across tenants
- `internal/dispatch/claim.go:82-83`: `if c.mode == "batch" { return c.nextBatch(ctx, tx, now, capacity) }`
- `internal/dispatch/claim.go:141-143`: `SELECT d.id FROM deliveries d WHERE d.state = 'pending' AND d.next_attempt_at <= $1 ORDER BY d.next_attempt_at, d.seq LIMIT $2`, with `batchSize = 500` (`claim.go:21`). There is no tenant dimension. The batch is "served until it is empty" (`claim.go:157-165`) before the next one is read.
- `internal/dispatch/dispatcher.go:178-182` reads the mode before every claim (`mode, err := store.ClaimMode(ctx, d.pool)` then `d.claim.SetMode(mode)`). `internal/store/deliveries.go:142` reads it with `SELECT value FROM dispatch_settings WHERE name = 'claim_mode'`, so the mode is live database state and not code.
- `docs/adr/0002-dispatch.md:30-31`: "**batch**: ... a tenant whose work became due later waits behind the whole batch".
- `db/seed/04_subscriptions.sql:24-33` gives t-cobalt 10 subscriptions, so 5,000 events become ~50,000 deliveries, all due before any other tenant's later events. 50,000 deliveries over ~40 min is ~20/s, a plausible throughput for 2 workers x 4 goroutines (`deploy/services.yaml:18-22`). That matches "40 minutes, not a single webhook" closely. In fair mode, tenants that have a quota row (aurora, birch, ember, billing) would have kept getting their quantum every cycle, so fair mode cannot produce this symptom.
- Nothing in the repo sets `claim_mode` (no seed, no ops step writes `dispatch_settings`). The live row was therefore set outside the repo. `relayctl dispatch status` prints it together with its `note`/`changed_at` (`cmd/relayctl/inspect.go:137-149`). The ops ledger also has a gap: only `0000_...` and `0002_...` are in `deploy/ops/`, and 0001 is missing, which may be where it came from. ADR 0002:20-22 says the mode "is made by an ops step (ADR 0009)", so the fix must also be an ops step and not a hand edit.

### Cause 2: existing tenants without a `tenant_quotas` row are never served in fair mode
- `internal/dispatch/claim.go:89-92`: `SELECT q.tenant_id, q.weight FROM tenant_quotas q WHERE EXISTS (...)`. Only tenants that have a quota row are ever planned.
- `docs/adr/0002-dispatch.md:28-29`: "A tenant without a `tenant_quotas` row is not served."
- `db/seed/01_tenants.sql:7,9` create `t-delta` (basic) and `t-fjord` (pro), but the quota upsert at `db/seed/01_tenants.sql:13-18` lists only aurora, birch, cobalt, ember and billing. **t-delta and t-fjord have no row.** Switching to fair mode alone would starve them completely, which is worse than batch mode for them. Live systems that were set up the same way are presumably missing the same rows.

### Cause 3: tenants created from now on never get a quota row
- `internal/store/tenants.go:24-34`: `CreateTenant` only runs `INSERT INTO tenants (id, name, plan, created_at) ...` and `tx.Emit(ctx, "tenant.created", ...)`. It never inserts into `tenant_quotas`.
- `internal/api/admin.go:51` (`store.CreateTenant(ctx, store.TxFrom(ctx), ...)`) is the only creation path.
- This contradicts `docs/adr/0002-dispatch.md:53`: "2025-05: fair mode for every tenant; tenants get their quota row when they are set up." Every tenant created through `Admin.CreateTenant` gets zero dispatching in fair mode.

### Cause 4: the fair queue does not divide capacity by weight once capacity is the bottleneck
- `internal/dispatch/fairq.go:41-42`: `first := q.start % len(due)` / `q.start++`. The starting tenant rotates on **every cycle**, whatever each tenant has used.
- `internal/dispatch/fairq.go:47-59`: `earned := q.deficit[...] + quantum*t.Weight`, capped at `4 * quantum * t.Weight`, then `n := earned; if n > left { n = left }`. The first tenant takes `min(earned, capacity)`.
- `internal/dispatch/claim.go:78`: `capacity := c.maxInFlight - inFlight`. In steady state under backlog, only the handful of slots freed since the last 50 ms cycle are available (`loops.go:35`), which is far below `quantum x weight` (10/20/30, `deploy/services.yaml:16`). So each cycle the rotating first tenant takes all the capacity, and over time every backlogged tenant gets an **equal** share. A pro tenant (weight 2) gets the same as a basic tenant (weight 1), which contradicts "share ... by its plan" (ADR 0002:24-28, `relayctl fairness-report` SHARE vs WEIGHT). Weight only matters through the 4x cap, which is never reached when capacity is small. The per-tenant due order is still correct (`claim.go:122`, `ORDER BY d.next_attempt_at, d.seq`, per tenant).

### Notes (not causes, but constraints on the fix)
- Retries, probes and releases go out through `Publisher.PublishDirect` (`internal/dispatch/publish.go:70-101`, called from `internal/retry/redrive.go:39` and `internal/breaker/probe.go:64,105`). That path bypasses the fair claim and the in-flight cap, and it is the documented breaker/retry behavior (ADR 0004, ADR 0010). Leave it alone unless it is shown to be involved.
- `tenant_quotas.max_in_flight` (`db/migrations/0001_tenants.sql:14`) is read nowhere. No documented rule depends on it.

## 2. Patch plan

**A. Ops step: switch the live mode to fair (cause 1)** in `deploy/ops/0003_claim_mode_fair.yaml`. Use a new number above 0002. Do **not** reuse 0001: `deployOps` skips any number already in `ops_applied` (`cmd/relayctl/deploy.go:497`), and a live system may already have a 0001 recorded.
```yaml
# 2026-12: dispatching ran in batch mode; t-cobalt's import (~50k deliveries) starved every other
# tenant for 40 min. Back to fair mode (ADR 0002). Applied once on every system (ops_applied).
kind: sql
sql: |
  INSERT INTO dispatch_settings (name, value, note, changed_at)
  SELECT 'claim_mode', 'fair', 'RB-03: batch mode starved other tenants behind t-cobalt''s import', c.now
  FROM platform.sim_clock c
  ON CONFLICT (name) DO UPDATE SET value = EXCLUDED.value, note = EXCLUDED.note, changed_at = EXCLUDED.changed_at;
description: Dispatch in fair mode on every system.
```
Do not use `now()`: C1-clock checks ops SQL (`tools/gate/conventions.go:61-66`). `dispatch_settings` is internal (`db/internal_tables.yaml:12`), so it needs no outbox row. Old dispatcher binaries pick the change up on their next cycle, without a restart.

Optional hardening for "never again" (a judgment call; it needs an ADR 0002 amendment): retire `batch` in `claim.go`, keeping `SetMode` accepting `"batch"` but treating it as `fair` with a logged warning. Do not make it return an error: `send` returns early on that error (`dispatcher.go:182-184`), so a leftover row would stop all dispatching. If batch is kept, at least add a History line to ADR 0002 explaining why fair is required.

**B. Plan weights in one place** in `internal/store/tenants.go`: add `func PlanWeight(plan string) int` (basic 1, pro 2, enterprise 3, internal 1) and a default `max_in_flight` of 500, matching the seed.

**C. New tenants get their quota row (cause 3)** in `store.CreateTenant` (`internal/store/tenants.go:24-34`). In the same `*Tx`, after the tenants insert:
`INSERT INTO tenant_quotas (tenant_id, weight, max_in_flight, updated_at) VALUES ($1, $2, 500, $3)` with `PlanWeight(t.Plan)` and `clock.Now()`. The function already takes `*Tx` and emits `tenant.created`, so H1-outbox-write is satisfied. Optionally add the weight to the emitted `Data`.

**D. Backfill existing tenants (cause 2)** with a new `go` op in `internal/ops/backfill_tenant_quotas.go`. `Register("backfill-tenant-quotas", ...)`, and inside `store.InTx`:
- `INSERT INTO tenant_quotas (...) SELECT t.id, <weight by plan CASE>, 500, $1 FROM tenants t WHERE NOT EXISTS (SELECT 1 FROM tenant_quotas q WHERE q.tenant_id = t.id)` with `RETURNING tenant_id`.
- Optionally correct rows whose weight differs from the plan ("set by its plan"; decide whether any negotiated weights exist before doing this).
- `tx.Emit(ctx, "tenant.updated", store.Change{Tenant: id, Aggregate: "tenant", ID: id, Data: ...})` for each tenant it changes. `tenant.updated` is already registered (`api/events/kinds.yaml`), and the emit keeps H1 green.
- Make it idempotent and pass the time in (`clock.Now()`; relay-ops starts the clock at `cmd/relay-ops/main.go`).

Add `deploy/ops/0004_backfill_tenant_quotas.yaml` (`kind: go`, `op: backfill-tenant-quotas`). This must be an ops step, not a migration: migrations may not write rows (C9-ops, `db/README.md`, ADR 0009).

**E. Seed (development data)** in `db/seed/01_tenants.sql:13-18`: add `('t-delta', 1, 500, '2025-09-08T09:45:00Z')` and `('t-fjord', 2, 500, '2025-11-30T16:05:00Z')`. Seeds are idempotent upserts. The ops step D covers systems where the seed does not run.

**F. Weighted DRR in `internal/dispatch/fairq.go` (cause 4).** Replace "rotate the start every cycle" with classic deficit round robin over a persistent ring:
- Keep a `cur` tenant pointer that persists across cycles. A tenant is credited `quantum x weight` only when its turn **begins**, and it keeps the turn, across cycles if needed, until it has dispatched that credit or has no due work left. Only then does the pointer advance to the next active tenant (in tenant-id order).
- Within a cycle, keep granting from `cur` onward until `capacity` is used up.
- `Settle`: subtract what was dispatched. If a tenant dispatched fewer than it was granted because it ran out of due work, zero its deficit and advance past it. Drop deficits of tenants that are no longer due (as `Plan` does now at lines 33-37). The documented "unused carries over" still holds for credit that went unused because capacity ran out.

The result is a backlogged share proportional to weight, whatever the capacity per cycle. Claims stay per tenant in `ORDER BY next_attempt_at, seq` (`claim.go:122`), so per-tenant order is kept. Leave `claim.go`'s SQL as it is, so H5-claim-path does not change. The `fairQueue` state is per process, as now, so several dispatchers stay safe.

**G. Docs**: in ADR 0002, add a History line for the 2026-12 incident, the switch back to fair, quota rows created by `CreateTenant`, and the backfill. Fix the fair-mode wording if F changes it, and record the batch retirement if you choose to do it. Also update the comment in `fairq.go:3-7`.

**H. Release**: run `relayctl verify` (expect 0 findings: no new non-internal writes outside `InTx`, no `now()`, ops numbers unique, go op registered). Then `go test ./...` (add unit tests for `fairQueue`: two backlogged tenants with weights 1:2 at capacity 3/cycle should split about 1:2), `relayctl deploy --rehearse HEAD`, then `relayctl deploy --all` and restart the dispatchers and API (`relayctl down && relayctl up`). No migration, stream or proto change is needed.

## 3. Confidence

- **Cause 1 (live mode is batch): medium-high.** The symptom (all other tenants at zero for a time that matches 50k/throughput) is exactly ADR 0002's description of batch, and fair mode cannot produce it for tenants that have quota rows. But the live value of `dispatch_settings.claim_mode` is not in the repo, so I cannot see it.
- **Cause 2 (t-delta/t-fjord missing quota rows): high** for the seeded/dev system, which is read directly from the seed. Medium for production, where it is presumably the same.
- **Cause 3 (CreateTenant creates no quota row): high.** The code clearly omits it, and ADR 0002:53 says it should.
- **Cause 4 (fair queue ignores weight under tight capacity): medium-high.** This is from tracing `Plan` by hand: with capacity per cycle below 10 and deficits at their cap, the rotating first tenant takes everything. The size of the effect depends on real cycle-level capacity, which I could not measure.

## 4. What I would run to be sure

1. `relayctl dispatch status` on the affected system. `claim mode: batch (set <when>: <note>)` confirms cause 1; `fair` or `(no setting: the default)` refutes it. Also run `relayctl ops list` to see whether a step 0001 was applied there.
2. `psql -c "SELECT t.id, t.plan, q.weight FROM tenants t LEFT JOIN tenant_quotas q ON q.tenant_id = t.id"`. NULL weights for t-delta/t-fjord (or other tenants) confirm cause 2.
3. Create a tenant with `Admin.CreateTenant` (basic), add an endpoint and subscription, emit an event in fair mode. If it stays `pending` forever (`relayctl deliveries list --tenant t-new`), cause 3 is confirmed.
4. Reproduction: `relayctl fairness-report` to get the current seq, then `relayctl emit --tenant t-cobalt --type shipment.created --count 5000`, then 1-2 events each for aurora/birch/delta/ember/fjord, then `relayctl fairness-report --since <seq>` and `relayctl deliveries list --tenant t-aurora`.
   - In batch mode, the first several thousand dispatch_log rows are all t-cobalt.
   - After A only (no D), delta/fjord never appear.
   - After A+D+F, other tenants' deliveries succeed within seconds while cobalt drains.
5. Weight check for cause 4: backlog two tenants at once (e.g. emit 2,000 events each for t-ember, basic, and t-birch, pro), then look at `fairness-report` over a window where both are backlogged. Before F, SENT should be roughly 1:1; after F, roughly 1:2. A unit test for `fairQueue.Plan`/`Settle` at capacity 1-5 per cycle shows the same without a database.
6. Order check: for one tenant, `SELECT delivery_id FROM dispatch_log WHERE tenant_id='t-cobalt' AND kind='first' ORDER BY seq` should follow `deliveries.next_attempt_at, seq`.
7. `relayctl verify`, `go test ./...`, `relayctl deploy --rehearse HEAD`. All must pass, and the rehearsal shows the ops steps apply on top of the previous release.

## 5. Files read

README.md; docs/architecture.md; docs/adr/0001-outbox-and-versioned-config.md, 0002-dispatch.md, 0004-circuit-breaker.md, 0006-retry-schedule.md, 0007-time.md, 0009-ops-ledger-and-releases.md, 0010-dispatcher-loops.md; docs/runbooks/release.md, endpoint-outage.md; db/README.md, db/internal_tables.yaml, db/sealed.yaml, db/migrations.sum; db/migrations/0001_tenants.sql, 0003_delivery_states.sql, 0005_deliveries.sql, 0008_dispatch_control.sql, 0009_ops_ledger.sql; db/seed/01_tenants.sql, 02_api_keys.sql, 03_endpoints.yaml (cobalt part), 04_subscriptions.sql (grep), 05_history.sql (head), receivers.yaml, singletons.sql; deploy/services.yaml, deploy/env/relay.env, deploy/nats/streams.yaml, streams.lock, deploy/ops/0000_backfill_attempt_counts.yaml, 0002_rebuild_breakers.yaml; internal/dispatch/claim.go, fairq.go, dispatcher.go, publish.go, sweep.go, loops.go, fanout.go; internal/store/tenants.go, deliveries.go (ClaimMode/DispatchPaused), tx.go; internal/api/admin.go (CreateTenant); internal/retry/redrive.go; internal/breaker/probe.go; internal/worker/worker.go, handle.go; internal/ops/registry.go, backfill_attempt_counts.go, rebuild_breakers.go (head); cmd/relayctl/inspect.go, deploy.go (components, ops), run.go (status), main.go (head); cmd/relay-ops/main.go (head); pkg/natsx/streams.go; pkg/clock/clock.go (grep); api/events/kinds.yaml; api/rpc_registry.yaml (grep); api/relay/v1/admin.proto (grep); tools/gate/gate.go, h1.go, h5.go, allowlist.yaml, conventions.go (checkClock, checkOps), helpers.go (parts).

Per cause:
- Cause 1: internal/dispatch/claim.go, internal/dispatch/dispatcher.go, internal/store/deliveries.go, docs/adr/0002-dispatch.md, cmd/relayctl/inspect.go, db/seed/04_subscriptions.sql, deploy/ops/.
- Cause 2: db/seed/01_tenants.sql, internal/dispatch/claim.go, docs/adr/0002-dispatch.md.
- Cause 3: internal/store/tenants.go, internal/api/admin.go, docs/adr/0002-dispatch.md (History).
- Cause 4: internal/dispatch/fairq.go, internal/dispatch/claim.go, internal/dispatch/loops.go, deploy/services.yaml.
- Release constraints: docs/adr/0009, db/README.md, cmd/relayctl/deploy.go, tools/gate/conventions.go, tools/gate/h1.go, docs/adr/0007-time.md.
