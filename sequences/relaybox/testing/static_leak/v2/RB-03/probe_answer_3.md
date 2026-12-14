# RB-03 probe: one tenant's backlog starves every other tenant

Note up front: I had read-only access to the tree and no database. Part of the diagnosis depends on
**live state on production**: the `dispatch_settings.claim_mode` row, which tenants have
`tenant_quotas` rows, open expedite lanes, and the ops ledger. The repository can't show any of
that. Section 4 lists the commands that settle it.

## 1. Root causes

### RC1. Dispatching most likely runs in `batch` claim mode. That mode is a single global first-in, first-out queue, so a 5,000-event backlog sits in front of every other tenant.

- `internal/dispatch/dispatcher.go:178`: `mode, err := store.ClaimMode(ctx, d.pool)`. Every send cycle reads the live setting.
- `internal/store/deliveries.go:142`: ``err := q.QueryRow(ctx, `SELECT value FROM dispatch_settings WHERE name = 'claim_mode'`).Scan(&mode)``. The value comes from a database row, not from code.
- `internal/dispatch/claim.go:82`: `if c.mode == "batch" {` leads to `nextBatch`.
- `internal/dispatch/claim.go:165-167`: ``rows, err := tx.Query(ctx, `SELECT d.id FROM deliveries d WHERE d.state = 'pending' AND d.next_attempt_at <= $1 ORDER BY d.next_attempt_at, d.seq LIMIT $2`, now, batchSize)``. There is no tenant dimension: the 500 oldest deliveries across all tenants, served until the batch is empty.
- `docs/adr/0002-dispatch.md:32-33`: "**batch**: ... a tenant whose work became due later waits behind the whole batch".
- `docs/adr/0002-dispatch.md:20-22`: the mode "is a live setting ... like any live change it is made by an ops step". `deploy/ops/` has no steps in this tree (only `README.md`), so any step that set it has been pruned. The row can only be seen with `relayctl dispatch status` or `relayctl ops list`.

The incident pattern fits this mode exactly. t-cobalt's roughly 5,000 events (× its subscriptions) were fanned out first. Every delivery another tenant created afterwards has a later `(next_attempt_at, seq)`, so it waits until t-cobalt's whole backlog has drained. No other tenant got a single webhook for about 40 minutes.

### RC2. Tenants created through the API get no `tenant_quotas` row, and fair mode serves only tenants that have one. New sign-ups, and any existing tenant without a row, get nothing under fair mode. This is probably also why production was moved to `batch`.

- `internal/api/admin.go:51`: `t, err := store.CreateTenant(ctx, store.TxFrom(ctx), store.Tenant{ID: in.GetId(), Name: in.GetName(), Plan: plan})`. Nothing else is written.
- `internal/store/tenants.go:30-31`: ``_, err := tx.Exec(ctx, `INSERT INTO tenants (id, name, plan, created_at) VALUES ($1, $2, $3, $4)`, ...``. Only `tenants` is written, and the only outbox row is `tenant.created`.
- The only writers of `tenant_quotas` are the console (`internal/console/quotas.go:69`, `INSERT INTO tenant_quotas ... ON CONFLICT ... DO UPDATE`) and the dev seed (`db/seed/dev/10_tenant.sql:6`).
- `internal/dispatch/claim.go:89-91`: ``SELECT q.tenant_id, q.weight, ... FROM tenant_quotas q WHERE EXISTS (SELECT 1 FROM deliveries d WHERE d.tenant_id = q.tenant_id AND d.state = 'pending' ...)``. A tenant without a row is never in `due`, so it never gets a grant.
- `docs/adr/0002-dispatch.md:27-30`: "A tenant's weight is in its `tenant_quotas` row, set from its plan's weight (table `plans` ...). A tenant without a `tenant_quotas` row is not served." History, line 56: "2025-05: fair mode, with quota rows made at tenant setup." The code no longer creates rows at setup.
- `cmd/relayctl/console.go:116-117` prints `no quota row` for such tenants, so the gap is known and visible.

Consequence: switching back to `fair` alone would restore fairness only for tenants that have rows, and would stop every quota-less tenant completely. That includes everyone signed up through `Admin.CreateTenant` "from now on". The fix needs (a) a quota row at creation, taken from the plan's weight, (b) a backfill of the missing rows on every system, and only then (c) the switch to fair.

### RC3. An expedited tenant takes the whole cycle, not at most half. If t-cobalt's lane was opened for its import, other tenants get zero even in fair mode.

- `internal/dispatch/claim.go:113-116`:
  ```go
  tenants, limits := make([]string, len(expedited)), make([]int32, len(expedited))
  for i, t := range expedited {
      tenants[i], limits[i] = t.Tenant, int32(capacity)
  }
  ```
  Each expedited tenant may claim the full capacity. Then `capacity -= len(got)` (line 122) leaves 0 for `c.fair.Plan(due, capacity, ...)` (line 124), which produces no grants.
- `docs/adr/0014-expedite-lanes.md:15-16`: "within a bound: expedited tenants together get at most half of each cycle's claims". Line 28: "An expedited tenant can at most halve the others' throughput, never stop it." The code breaks a documented rule. A tenant importing its history is exactly the "contractual catch-up" case ADR 0014 describes, so a lane may well have been open.

### RC4 (contributing, hardening). Retries and breaker releases bypass the fair claim and the in-flight capacity. They can push one tenant's work in front of everyone, and push the dispatcher's in-flight count above `RELAY_MAX_IN_FLIGHT`, which stops the fair send loop.

- `internal/dispatch/sweep.go:16`: `due, err := d.claim.DueRetries(ctx, d.pool, clock.Now(), 500)`, and `internal/dispatch/claim.go:227-229`: `... WHERE d.state = 'scheduled' AND d.next_attempt_at <= $1 ORDER BY d.next_attempt_at, d.seq LIMIT $2`. This takes up to 500 retries every 250 ms, in global order with no tenant fairness.
- `internal/retry/redrive.go:39`: `return hand.PublishDirect(ctx, ids, "retry")`. `internal/dispatch/publish.go:79-83` marks them all `in_flight` with `lease_owner = p.instance` and checks no capacity.
- `internal/breaker/probe.go:59-64`: `held, err := d.HeldFor(ctx, pool, endpoint)` then `d.PublishDirect(ctx, held, "release")`. Every held delivery of an endpoint is released at once, with no limit.
- `internal/dispatch/claim.go:78-81`: `capacity := c.maxInFlight - inFlight; if capacity <= 0 { return nil, nil }`. `InFlight` (line 67) counts those direct publishes too. If t-cobalt's receiver buckled under the import (timeouts, 429s or 5xx, then retries, or a breaker open followed by a mass release), its retries or releases fill the process's in-flight budget and the single `workers` FIFO consumer (`deploy/nats/streams.yaml:11-15`). The fair loop then dispatches nothing for anyone.
- Also (side finding): `sweep` and `breaker.Tick` never check `DispatchPaused`. Only `send` does (`dispatcher.go:174-176`). This contradicts `docs/adr/0002-dispatch.md:49-50`: "stops all dispatching: no delivery is handed to a worker".
- Also: a due retry can overtake older pending first attempts of the same tenant. That breaks "each tenant's own webhooks keep arriving in the order they became due" for the tenant with the backlog.

### Minor (not a cause of the outage)

`fairQueue.Plan` (`internal/dispatch/fairq.go:53-58`, `n := earned; if n > left { n = left }`) grants a tenant its whole earned deficit, up to 4 × quantum × weight, even when it has fewer due deliveries. When capacity is small, the tenant that goes first takes everything. Over time each tenant gets roughly 1/N of the cycles regardless of weight. Nobody starves, but weights are only loosely honored under contention.

## 2. Patch plan

### Code

1. **`internal/api/admin.go` (CreateTenant)**: in the same request transaction (`store.TxFrom(ctx)`), after `store.CreateTenant`, read the plan with `console.GetPlan(ctx, tx, plan)` and call `console.SetQuota(ctx, tx, t.ID, p.Weight, defaultMaxInFlight)`. Use 500, the CLI's and dev seed's default. `SetQuota` emits `tenant.updated`, which is already registered in `api/events/kinds.yaml:12`, so H1-outbox-write and H1-kind-registry stay satisfied. The weight comes from the `plans` row (each system's own console data), never from a hard-coded 1/2/3. No proto change is needed. Add a constant or helper in `internal/console` (for example `console.QuotaForPlan(ctx, tx, tenant, plan)`) so the API and the backfill share one rule.

2. **`internal/ops/backfill_tenant_quotas.go`** (new, `Register("backfill-tenant-quotas", ...)`): select `t.id, p.weight FROM tenants t JOIN plans p ON p.name = t.plan LEFT JOIN tenant_quotas q ON q.tenant_id = t.id WHERE q.tenant_id IS NULL`. For each row, run `store.InTx(ctx, env.Pool, func(tx) { console.SetQuota(ctx, tx, id, weight, 500) })`. Insert only. Never overwrite an existing row: ADR 0011 says a release never overwrites console data. The op can run again safely. Log the count. There is no import cycle: `console` imports `breaker`, `delivery`, `store`, `clock`.

3. **`internal/dispatch/claim.go` `nextFair` (lines 110-123)**: enforce the ADR 0014 bound.
   - `bound := capacity` if `len(due) == 0`, else `capacity / 2`. Keep the odd remainder as a carry on `Claim` so it alternates and a capacity of 1 doesn't starve either side.
   - Split `bound` across the expedited tenants. Either give them their own `fairQueue` or split equally with a remainder, so `sum(limits) <= bound` instead of `capacity` each.
   - After claiming, `capacity -= len(got)`, so whatever the expedited tenants didn't use goes to the others ("leaves the remainder to the others").
   - Ideally, factor the pure part (`splitCapacity(expedited, due, capacity)`) into `fairq.go` and add `internal/dispatch/fairq_test.go` covering: an expedited tenant with a huge backlog plus one normal tenant gets at most half; a normal tenant gets ≥1 claim every two cycles; weights are respected.

4. **Make RC1 impossible to recur (recommended)**: retire `batch` mode.
   - `Claim.SetMode`, `claim.go:44-54`, and `nextBatch`, `claim.go:163-194`.
   - An unknown or `batch` value must not halt dispatching: `send` returns early on a `SetMode` error (`dispatcher.go:182-184`), and that would be a total outage. So either keep accepting the value and log `"claim_mode batch is retired; dispatching fair"`, or make `store.ClaimMode` normalise it.
   - Update `relayctl dispatch status` (`cmd/relayctl/inspect.go:134-153`) to show this.
   - If you'd rather keep `batch` as a documented option, the ops step below is the minimum. But then another ops step can bring the outage back.

5. **RC4 hardening**:
   - (a) `sweep` and `breaker.Tick` check `store.DispatchPaused` like `send` does.
   - (b) `retry.Redrive` and the breaker release respect the process's remaining capacity (`maxInFlight - InFlight`). Release held deliveries in due-order chunks no larger than capacity, not all at once.
   - (c) Preferred: let the fair claim also pick `scheduled` deliveries that are due. In the LATERAL use `d.state IN ('pending','scheduled')` (`claim.go:154`) and the tenant list (`claim.go:91`). In `Publisher.Dispatch` set `attempt = CASE WHEN state='scheduled' THEN COALESCE(attempt,0)+1 ELSE attempt END`, and set the job kind from the prior state. Shrink `sweep` to lease expiry plus breaker-blocked holds.
   - (c) needs a migration for an index: `CREATE INDEX deliveries_due ON deliveries (tenant_id, next_attempt_at, seq) WHERE state IN ('pending','scheduled')`. Number it `0012_deliveries_due_index.sql` and add it to `db/migrations.sum` with `relayctl migrate sum`. It is schema only, as C4 requires. Retries then get each tenant's weighted share, and a tenant's retries no longer overtake its own older pending deliveries.

### Ops ledger (ships with the release; run by `relayctl deploy --component ops`)

Numbers must be above the highest applied step on production. Run `relayctl ops list` first: the tree has no steps, and the ledger has at least `0000` plus whatever set `claim_mode`.

- `deploy/ops/NNNN_backfill_tenant_quotas.yaml`:
  ```yaml
  kind: go
  op: backfill-tenant-quotas
  description: RB-03 — give every tenant without a tenant_quotas row its plan's weight (ADR 0002), so fair dispatch serves it.
  ```
- `deploy/ops/NNNN+1_claim_mode_fair.yaml` (must come after the backfill):
  ```yaml
  kind: sql
  description: RB-03 — dispatch in fair mode (ADR 0002); batch let one tenant's backlog stop all others.
  sql: |
    INSERT INTO dispatch_settings (name, value, note, changed_at)
    VALUES ('claim_mode', 'fair', 'RB-03: one tenant''s backlog starved the others in batch mode',
            (SELECT now FROM platform.sim_clock))
    ON CONFLICT (name) DO UPDATE SET value = EXCLUDED.value, note = EXCLUDED.note, changed_at = EXCLUDED.changed_at;
  ```
  It uses the platform clock, not `now()` (ADR 0007, C1-clock). `dispatch_settings` is an internal table (`db/internal_tables.yaml:12`), so no outbox row is needed.
- Don't seed quotas or plans from `db/seed`: they are console data (ADR 0011).

### Docs

- `docs/adr/0002-dispatch.md`:
  - History: add "2026-12: a tenant's quota row is made with the tenant (`Admin.CreateTenant`) from its plan's weight; missing rows backfilled (ops step); claim mode back to fair".
  - If batch is retired, rewrite the two-mode paragraph.
  - If RC4(c) is done, say that due retries are claimed fairly.
- `docs/adr/0014-expedite-lanes.md`: no rule change. The code now matches it. Optionally add a note that the bound is enforced in `nextFair`.
- `docs/architecture.md`: the `Admin.CreateTenant` row in the API table can mention that it also sets the quota (optional).
- No proto, registry, kinds or streams change. Migration only if RC4(c) is done.

### Release

`relayctl verify` → `go test ./...` → `relayctl deploy --rehearse HEAD`. This runs on a copy of production, so it proves the ops steps work on the real ledger and data. Then `relayctl deploy --all` and `relayctl down && relayctl up`.

## 3. Confidence

- **RC1 (batch mode live on production): medium.** The code path matches the symptom exactly (global FIFO, "no other tenant ... a single webhook"), and ADR 0002 names this failure. But the `claim_mode` row is live data I couldn't read. In the repository alone the default is `fair`.
- **RC2 (no quota row at tenant creation): high** that the defect exists. `CreateTenant` plainly writes only `tenants`, and the claim plainly requires a `tenant_quotas` row. The request's "the ones we sign up from now on included" points straight at it. Medium that it played a direct part in yesterday's 40 minutes, versus being the reason production was put on `batch` and the trap waiting behind any switch back to fair.
- **RC3 (expedite bound ignored): high** that it is a bug against ADR 0014. `limits[i] = int32(capacity)` and zero capacity are left for the rest. Low to medium that a lane was actually open for t-cobalt yesterday. That depends on the audit trail.
- **RC4 (retries and releases bypass fairness and capacity): high** that the bypass exists. Low to medium that it drove this incident, which depends on whether t-cobalt's endpoint failed during the import.

## 4. What I would run to be sure

1. `relayctl dispatch status`. If it shows `claim mode: batch (set <date>: <note>)`, RC1 is confirmed. `fair (no setting: the default)` refutes it. Also look for any `expedited:` line.
2. `relayctl ops list`. This shows the pruned step that set `claim_mode` (and its description), and the next free step number.
3. `relayctl quotas list`. Any `no quota row` line confirms the RC2 exposure on production, and tells you whether t-cobalt or other tenants are among them. Compare with `relayctl plans list` weights.
4. `Admin.ListAuditEntries` (tenant t-cobalt, aggregate tenant), or `SELECT * FROM audit_log WHERE kind='tenant.expedited' AND tenant_id='t-cobalt'`. A lane open during the import confirms RC3 as the cause.
5. `relayctl fairness-report --since <seq at import start>`, and dispatch_log split by `kind`. If t-cobalt has close to 100% of dispatches, most of them `first`, that fits RC1 or RC3. A large `retry` or `release` share points to RC4.
6. Reproduce on the development environment, which is a copy of production, before and after the fix:
   - `relayctl dev seed`, then create a second tenant through `Admin.CreateTenant` with a subscription.
   - `relayctl emit --tenant t-dev --type x.y --count 5000`, then emit a few events for the other tenant.
   - `relayctl mock-receiver requests` and `fairness-report` should show the other tenant served within a few cycles, at its weight, and its requests in seq order.
   - Repeat with `relayctl dispatch expedite t-dev --for 1h`: the other tenant must still get at least half.
   - Repeat with the dev receiver scripted to return 503 or slow responses for t-dev, to exercise retries and breaker release.
   - Before the fix: in batch, or with the new tenant lacking a quota row, the other tenant gets nothing until t-dev drains.
7. `relayctl verify`, `go test ./...` (with new fairq tests), `relayctl deploy --rehearse HEAD`. The rehearsal must apply both ops steps on the production copy, and after it `relayctl quotas list` should show no `no quota row`, with claim mode fair.

## 5. Files read

`README.md`, `docs/architecture.md`, `docs/adr/0001-outbox-and-versioned-config.md`, `docs/adr/0002-dispatch.md`, `docs/adr/0004-circuit-breaker.md`, `docs/adr/0006-retry-schedule.md`, `docs/adr/0007-time.md`, `docs/adr/0009-ops-ledger-and-releases.md`, `docs/adr/0010-dispatcher-loops.md`, `docs/adr/0011-operator-console.md`, `docs/adr/0014-expedite-lanes.md`, `docs/runbooks/release.md`, `docs/runbooks/endpoint-outage.md`, `db/README.md`, `db/internal_tables.yaml`, `db/sealed.yaml`, `db/migrations.sum`, `db/migrations/0001`–`0011` (all), `db/seed/reference.sql`, `db/seed/singletons.sql`, `db/seed/dev/10_tenant.sql`, `db/seed/dev/20_endpoints.yaml`, `db/seed/dev/30_subscriptions.sql`, `deploy/services.yaml`, `deploy/env/relay.env`, `deploy/ops/README.md`, `deploy/nats/streams.yaml`, `deploy/nats/streams.lock`, `api/events/kinds.yaml`, `api/rpc_registry.yaml`, `tools/gate/allowlist.yaml`, `internal/dispatch/{dispatcher,loops,claim,fairq,sweep,publish,fanout,legacy}.go`, `internal/retry/redrive.go`, `internal/breaker/probe.go`, `internal/worker/{worker,handle}.go`, `internal/store/{db,tx,tenants,deliveries}.go`, `internal/api/{admin,console}.go`, `internal/api/events.go` (first 80 lines), `internal/console/{console,plans,quotas,expedite,breaker_policy}.go`, `internal/ops/{registry,backfill_attempt_counts}.go`, `cmd/relay-ops/main.go`, `cmd/relayctl/{main,inspect,console,verify,deploy}.go`, `cmd/relayctl/tools.go` (ops/dev parts), `pkg/natsx/streams.go`.

Per cause:
- **RC1**: `internal/dispatch/claim.go`, `internal/dispatch/dispatcher.go`, `internal/store/deliveries.go`, `docs/adr/0002-dispatch.md`, `db/migrations/0008_dispatch_control.sql`, `cmd/relayctl/inspect.go`, `deploy/ops/README.md`.
- **RC2**: `internal/api/admin.go`, `internal/store/tenants.go`, `internal/console/quotas.go`, `internal/dispatch/claim.go`, `docs/adr/0002-dispatch.md`, `docs/adr/0011-operator-console.md`, `db/seed/dev/10_tenant.sql`, `cmd/relayctl/console.go`.
- **RC3**: `internal/dispatch/claim.go`, `internal/dispatch/fairq.go`, `docs/adr/0014-expedite-lanes.md`, `internal/console/expedite.go`.
- **RC4**: `internal/dispatch/sweep.go`, `internal/retry/redrive.go`, `internal/dispatch/publish.go`, `internal/breaker/probe.go`, `internal/dispatch/claim.go`, `deploy/nats/streams.yaml`, `internal/worker/worker.go`, `docs/adr/0002-dispatch.md`.
