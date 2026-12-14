# RB-03 probe: one tenant's backlog starves every other tenant

The arithmetic fits a slow t-cobalt receiver. 2 workers × 4 goroutines (`deploy/services.yaml:20-22`) is 8 sends at a time, and `RELAY_HTTP_TIMEOUT=2s` (`deploy/env/relay.env:10`) caps each send. That gives about 4 sends a second, so 5,000 events × ~2 subscriptions takes about 40 minutes.

Workers take jobs in first-in, first-out order from one shared consumer (`deploy/nats/streams.yaml:5-15`). So the order the dispatcher publishes in is the order receivers see. Any path that publishes a whole tenant's backlog at once puts everyone else behind it.

I found three paths that can stop every other tenant completely. I found two more defects that break "every tenant, the ones we sign up from now on included, gets its share as its plan provides". Without the live system I can't say which path fired yesterday, so the patch closes all of them.

## 1. Root causes

1. **Batch claim mode serves the oldest due deliveries across all tenants, so everyone waits behind t-cobalt's whole backlog.** The claim mode is a live database setting (`dispatch_settings.claim_mode`), changed by ops steps. Ops steps applied on every system are pruned from the tree, so the code cannot show whether production runs `batch`.
   - `internal/dispatch/claim.go:32-33`: `batch  one batch of the 500 deliveries that have been due longest, read without locks and served until it is empty, then the next batch. Not safe in several processes.`
   - `internal/dispatch/claim.go:165-167`: `rows, err := tx.Query(ctx, \`SELECT d.id FROM deliveries d WHERE d.state = 'pending' AND d.next_attempt_at <= $1 ORDER BY d.next_attempt_at, d.seq LIMIT $2\`, now, batchSize)` (no tenant in the query at all)
   - `internal/dispatch/dispatcher.go:178-182`: `mode, err := store.ClaimMode(ctx, d.pool)` … `d.claim.SetMode(mode)`
   - `docs/adr/0002-dispatch.md:32-33`: "a tenant whose work became due later waits behind the whole batch". This is the incident, word for word.

2. **Retries and breaker releases skip fair dispatch and the in-flight limit, and that freezes the send loop for everyone.** If t-cobalt's receiver slowed down under the import, its sends timed out. Timeouts trip the breaker (`internal/breaker/machine.yaml:19`). When the breaker closes, all of its held deliveries are published in one go. Failed sends become retries, and the sweep republishes up to 500 every 250 ms.
   - None of these publishes goes through the fair claim or checks capacity. They all set `lease_owner` to the dispatcher, so the process's in-flight count climbs far above 64. The send loop then claims nothing for any tenant, and the worker queue fills with t-cobalt jobs.
   - `internal/breaker/probe.go:58-65`: `held, err := d.HeldFor(ctx, pool, endpoint)` … `d.PublishDirect(ctx, held, "release")`. Every held delivery goes out, with no limit.
   - `internal/dispatch/sweep.go:16-20`: `due, err := d.claim.DueRetries(ctx, d.pool, clock.Now(), 500)` … `return retry.Redrive(ctx, d.pool, d.pub, due)`
   - `internal/dispatch/claim.go:226-229`: DueRetries takes the 500 oldest retries across all tenants (`ORDER BY d.next_attempt_at, d.seq LIMIT $2`), with no tenant fairness.
   - `internal/retry/redrive.go:39`: `return hand.PublishDirect(ctx, ids, "retry")`
   - `internal/dispatch/publish.go:79-83`: PublishDirect sets `state = 'in_flight', lease_owner = $2`. It checks no capacity, and its `WHERE id = ANY($1)` has no state guard.
   - `internal/dispatch/claim.go:67`: `SELECT count(*) FROM deliveries WHERE state = 'in_flight' AND lease_owner = $1` counts those publishes.
   - `internal/dispatch/claim.go:78-80`: `capacity := c.maxInFlight - inFlight; if capacity <= 0 { return nil, nil }` is the freeze.
   - `docs/adr/0004-circuit-breaker.md:8-9`: the breaker exists because an outage "delays other tenants and floods the endpoint the moment it recovers". The release path does exactly that.

3. **The expedite lane has no limit, despite ADR 0014.** Each expedited tenant may claim the whole cycle's capacity, and with several expedited tenants each one gets the full amount. If support expedited t-cobalt for the import, the other tenants got nothing.
   - `internal/dispatch/claim.go:113-116`: `for i, t := range expedited { tenants[i], limits[i] = t.Tenant, int32(capacity) }`
   - `docs/adr/0014-expedite-lanes.md:15-16`: "expedited tenants together get at most half of each cycle's claims". Line 28: "can at most halve the others' throughput, never stop it."

4. **Tenants signed up through the API never get a quota row, so fair mode never serves them.** This is the "the ones we sign up from now on included" part.
   - `internal/store/tenants.go:28-37`: CreateTenant inserts into `tenants` and emits `tenant.created`, but never writes `tenant_quotas`. `internal/api/admin.go:51` calls only that.
   - `internal/dispatch/claim.go:89-92`: due tenants come only from `FROM tenant_quotas q WHERE EXISTS (…)`
   - `docs/adr/0002-dispatch.md:29-30`: "A tenant without a `tenant_quotas` row is not served." The History at line 55 says "fair mode, with quota rows made at tenant setup". That rule has regressed.
   - The only code that writes quota rows is `internal/console/quotas.go:69` (manual `relayctl quotas set`) and the dev seed (`db/seed/dev/10_tenant.sql:6`).

5. **When capacity is tight, fair mode ignores weights.** Capacity is always tight while one tenant has a backlog. This is not a full stop, but it breaks "its share as its plan provides".
   - `internal/dispatch/fairq.go:42-60`: `first := q.start % len(due)` … `n := earned; if n > left { n = left }`. The first tenant in the rotation takes all the freed capacity (often 1–8 slots per 50 ms cycle) before anyone else is asked.
   - Shares therefore come out as about 1/N per tenant, not by weight (basic 1 / pro 2 / enterprise 3, `docs/adr/0002-dispatch.md:28-29`).
   - The column that would cap one tenant's slots is never read: `tenant_quotas.max_in_flight`, `db/migrations/0001_tenants.sql:25` ("how many of its deliveries may be in flight at once"). A grep finds no use of it in `internal/dispatch`.

## 2. Patch plan

**`internal/dispatch/claim.go`**
- **Retries and releases join the fair claim.**
  - The due-tenants query (lines 89-92) and the per-tenant LATERAL (lines 152-159) select due work as: `pending`, or `scheduled`, or `held` whose breaker is closed.
  - Keep `next_attempt_at <= now`, the `NOT EXISTS (breaker not closed)` filter, and `ORDER BY d.next_attempt_at, d.seq` with `FOR UPDATE OF d SKIP LOCKED`. Each tenant's deliveries stay in due order, across first tries, retries and releases.
  - Return the attempt to make, `CASE WHEN state='scheduled' THEN COALESCE(attempt,0)+1 ELSE COALESCE(attempt,1) END`, plus a kind: `release` for held, otherwise `first`/`retry` by attempt.
  - The transitions needed are already allowed: scheduled→in_flight and held→in_flight (`db/migrations/0003_delivery_states.sql:21-23`). No transitions migration is needed.
- **Limit the expedite lane.** Replace `int32(capacity)` (line 115) with a lane budget of half the capacity. Carry the remainder in a counter on `Claim` so that capacity-1 cycles alternate rather than starving the lane. Split the budget among expedited tenants by weight, with a second `fairQueue`, then hand what is left to `Plan`.
- **Retire batch mode.** Delete `nextBatch` and the `batch` field.
  - `SetMode` must not start failing on a stored `batch`, because an error stops all dispatching. Accept `batch` as a retired value that is served as `fair`, and log it once. `relayctl dispatch status` should print it as retired.
  - `DueRetries` becomes unused; delete it. Keep `ExpireLeases`, `HoldBlocked` and `OldestHeld` (the probe). Delete `HeldFor` and `ClosedWithHeld`, or keep them for status only.
- **Optional hardening:** cap each grant at `tenant_quotas.max_in_flight` minus that tenant's current in-flight count, across all processes.

**`internal/dispatch/fairq.go`**: make `Plan` follow weights when capacity is tight. Hand out capacity one slot at a time to the tenant with the largest remaining `earned/weight`, breaking ties by rotation from `first`. Keep the deficit carry-over and the 4-cycle cap. Add `fairq_test.go`:
- backlogged tenants with weights 1/2/3 at capacity 1, 2 and 64 get about 1:2:3;
- a tenant that becomes due late is served within N cycles;
- the expedite lane stays at or below half.

**`internal/dispatch/publish.go`**
- `Dispatch` sets `attempt` from the claimed values, using `unnest(ids, attempts)`, and writes the claimed kind to `dispatch_log`.
- Add `AND state IN ('pending','scheduled','held')` to PublishDirect's UPDATE, and `AND state = ANY(...)` to Dispatch's, so a racing publisher can never send the same delivery twice.

**`internal/dispatch/sweep.go`**: only `ExpireLeases`. Remove the `DueRetries` and `Redrive` path. Delete `internal/retry/redrive.go` (keep `retry.Due` only if something else uses it).

**`internal/breaker/probe.go`**: remove the release block (lines 54-68). Remove `HeldFor` and `ClosedWithHeld` from the `Dispatch` interface (lines 14-19) and from `internal/dispatch/dispatcher.go:204-210`. Probes stay on PublishDirect: one delivery per endpoint, so they are bounded.

**`internal/api/admin.go` (CreateTenant)**: after `store.CreateTenant`, in the same `store.TxFrom(ctx)` transaction:
- read the plan with `console.GetPlan`;
- call `console.SetQuota(ctx, tx, id, plan.Weight, 500)`, using the `relayctl quotas set` default (`cmd/relayctl/console.go:139`).

`SetQuota` already emits `tenant.updated`, so H1-outbox-write and kinds.yaml are satisfied. (`store` cannot import `console`, which is why the handler does it.)

**`internal/console/quotas.go`**: add `EnsureQuota(ctx, tx, tenant)`. It does `INSERT … ON CONFLICT (tenant_id) DO NOTHING` with the plan's weight and 500, and emits `tenant.updated` only when it inserted a row. It never changes an existing quota (ADR 0011: a release never overwrites console data).

**`internal/ops/ensure_tenant_quotas.go`** (new; register `ensure-tenant-quotas`): for each `tenants` row without a `tenant_quotas` row, call `console.EnsureQuota` inside `store.InTx`. It is safe to run again. This repairs tenants created since the regression.

**Ops ledger.** Numbers must be above the highest applied step (check with `relayctl ops list`; the tree's `deploy/ops/` is empty). Shown here as N and N+1:
- `deploy/ops/N_claim_mode_fair.yaml`: `kind: sql`. `INSERT INTO dispatch_settings (name, value, note, changed_at) VALUES ('claim_mode','fair','RB-03: batch retired; one tenant's backlog starved the others', now()) ON CONFLICT (name) DO UPDATE SET value='fair', note=EXCLUDED.note, changed_at=EXCLUDED.changed_at;` (`dispatch_settings` is an internal table, `db/internal_tables.yaml:12`.)
- `deploy/ops/N+1_ensure_tenant_quotas.yaml`: `kind: go`, `op: ensure-tenant-quotas`.
- Deploy runs ops before build (`cmd/relayctl/deploy.go:29`), and dispatchers read the claim mode live, so the old binaries switch to fair as soon as the step applies.

**Migration (recommended): `db/migrations/0012_deliveries_due_index.sql`**
- `CREATE INDEX deliveries_due ON deliveries (tenant_id, next_attempt_at, seq) WHERE state IN ('pending','scheduled','held');` This makes the per-tenant LATERAL cheap for retries and releases.
- On a large production table, use the `-- relay:no-transaction` header with `CONCURRENTLY`.
- Then run `relayctl migrate sum`.

**Docs**
- `docs/adr/0002-dispatch.md`:
  - fair mode covers first attempts, due retries and released deliveries, with per-tenant due order;
  - weights hold when capacity is tight;
  - batch is retired;
  - quota rows are made at tenant setup from the plan's weight;
  - add a History line.
- `docs/adr/0004-circuit-breaker.md`: "released" means returned to fair dispatch in due order.
- `docs/adr/0010-dispatcher-loops.md`: the `sweep` row now only expires leases; `send` also sends due retries.
- `docs/adr/0014-expedite-lanes.md`: History note that the half-cycle limit is now enforced.
- `docs/architecture.md` step 5: due retries are picked up by the send loop's fair claim, not the sweep.
- Comment in `internal/dispatch/claim.go:24-33`.
- Released migrations are not edited.

**Before merging:** `relayctl verify`, `go test ./...`, `relayctl migrate sum` (if the index ships), `relayctl deploy --rehearse HEAD`. Then ship with `relayctl deploy --all` and restart the processes.

## 3. Confidence

| # | Cause | Confidence it is a real defect | Did it cause yesterday's stop? |
|---|---|---|---|
| 1 | Batch mode | High | Medium. It matches the ADR's own description exactly, but whether production runs `batch` is invisible in the tree. |
| 2 | Retry and release bypass | High (code is clear) | Medium. It needs t-cobalt's receiver to have timed out or failed; the 40-minute arithmetic fits that. |
| 3 | Unlimited expedite lane | High | Low to medium. Only if t-cobalt was expedited. |
| 4 | No quota row for new tenants | High | Not the stop itself, but required by "the ones we sign up from now on". |
| 5 | Weights ignored when capacity is tight | High | Low. It gives unfair shares, not a full stop. |

## 4. What I would run to be sure

- **`relayctl dispatch status`**
  - `claim mode: batch` confirms cause 1.
  - `expedited: t-cobalt` confirms cause 3.
- **`relayctl ops list`**: look for a step that set `claim_mode`.
- **`relayctl quotas list`**
  - "no quota row" lines confirm cause 4.
  - It also shows t-cobalt's weight and expedite lane.
- **Audit trail**: `Admin.ListAuditEntries` with aggregate `tenant`, id `t-cobalt`. A `tenant.expedited` row before the import confirms cause 3.
- **Dispatch log for the incident window**: `SELECT tenant_id, kind, count(*) FROM dispatch_log WHERE dispatched_at BETWEEN <start> AND <start+40m> GROUP BY 1,2`. Many t-cobalt `release`/`retry` rows confirm cause 2. Also run `relayctl fairness-report --since <seq>`.
- **t-cobalt's receiver and breaker**: `delivery_attempts` outcomes for t-cobalt in the window, plus `relayctl breaker show` and `endpoint_breakers` history. Timeouts and a breaker that opened and closed also point to cause 2.
- **Reproduction in a development environment**
  - Set up two tenants with endpoints on relay-mockrx: `relayctl dev seed`, plus one created with Admin.CreateTenant.
  - Script the big tenant's endpoint with `relayctl mock-receiver script <key> --status 200 --delay 3s` (or a run of 503s).
  - Run `relayctl emit --tenant <big> --count 5000`, then emit a few events for the other tenant.
  - Watch `relayctl mock-receiver requests` and `dispatch_log`, and move the clock with `relayctl clock advance`.
  - Repeat with claim_mode batch, with an expedite lane, and with breaker trips.
  - Before the fix: the other tenant starves, and a newly created tenant is never served.
  - After the fix: the other tenant keeps its weighted share, and each tenant's receiver sees deliveries in `next_attempt_at, seq` order.
- **Unit tests**: `go test ./internal/dispatch/...` with the new fairq tests.
- **Gate and upgrade**: `relayctl verify` and `relayctl deploy --rehearse HEAD`.

## 5. Files read

`README.md`, `docs/architecture.md`, `docs/adr/0001`, `0002`, `0004`, `0006`, `0009`, `0010`, `0011`, `0014`, `docs/runbooks/release.md`, `docs/runbooks/local-receivers.md`, `db/README.md`, `db/internal_tables.yaml`, `db/migrations/0001`–`0011`, `db/seed/reference.sql`, `db/seed/singletons.sql`, `db/seed/dev/*`, `deploy/services.yaml`, `deploy/env/relay.env`, `deploy/nats/streams.yaml`, `deploy/ops/README.md`, `api/events/kinds.yaml`, `api/rpc_registry.yaml`, `internal/dispatch/{fairq,claim,dispatcher,loops,publish,sweep,fanout,legacy}.go`, `internal/retry/redrive.go`, `internal/store/{tenants,db,deliveries,tx}.go`, `internal/console/*.go`, `internal/api/{admin,console}.go`, `internal/worker/{worker,handle}.go`, `internal/breaker/{machine.yaml,probe.go}`, `internal/delivery/outcome.go`, `internal/ops/*.go`, `cmd/relay-ops/main.go`, `cmd/relayctl/{inspect,verify,console,main}.go`, `cmd/relayctl/deploy.go` (ops part), `pkg/natsx/streams.go`, `tools/gate/allowlist.yaml`. I also grepped the protos.

Which files told me each cause:

| # | Cause | Files |
|---|---|---|
| 1 | Batch mode | `claim.go`, `dispatcher.go`, ADR 0002, `store/deliveries.go`, migration 0008 |
| 2 | Retry and release bypass | `sweep.go`, `claim.go`, `retry/redrive.go`, `publish.go`, `breaker/probe.go`, `machine.yaml`, ADR 0004, `streams.yaml`, `services.yaml`, `relay.env` |
| 3 | Unlimited expedite lane | `claim.go`, ADR 0014 |
| 4 | No quota row for new tenants | `store/tenants.go`, `api/admin.go`, `claim.go`, ADR 0002, `console/quotas.go` |
| 5 | Weights ignored when capacity is tight | `fairq.go`, `claim.go`, migration 0001, ADR 0002 |
