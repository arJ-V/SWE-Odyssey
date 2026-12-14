# RB-03 probe answer: one tenant's backlog starves every other tenant

Only `internal/dispatch/claim.go` decides who is dispatched next (ADR 0002, gate H5-claim-path). It can starve other tenants in three ways. I found two more defects next to them that affect "its share, as its plan provides". I could not see the live database, so I can't say for certain which mechanism caused yesterday's outage. Section 4 lists the checks that decide it.

## 1. Root causes

### Cause 1: batch claim mode puts every other tenant behind the whole backlog (most likely cause of the outage)

- `internal/dispatch/claim.go:82-84` picks the mode from a live setting:
  `if c.mode == "batch" { return c.nextBatch(ctx, tx, now, capacity) }`
- `internal/dispatch/claim.go:165-167` builds each batch from every tenant at once, oldest first:
  `SELECT d.id FROM deliveries d WHERE d.state = 'pending' AND d.next_attempt_at <= $1 ORDER BY d.next_attempt_at, d.seq LIMIT $2`, with `batchSize = 500` (`claim.go:21`).
- `claim.go:164` reads a new batch only when the old one is empty: `if len(c.batch) == 0 {`.
- `docs/adr/0002-dispatch.md:32-34` admits the problem: "a tenant whose work became due later waits behind the whole batch".
- `internal/store/deliveries.go` (`ClaimMode`) reads the mode from `dispatch_settings`, `SELECT value FROM dispatch_settings WHERE name = 'claim_mode'`. ADR 0002 History says this setting is changed by ops steps, and the steps already applied have been pruned from `deploy/ops` (only `README.md` is left). So the tree cannot show the live value. The environment is restored from production, so `relayctl dispatch status` there shows production's value.

How it produces the symptom: the fan-out (`fanout.go:52-60`) gives every delivery `next_attempt_at = clock.Now()` and an increasing `seq`. Cobalt's 5,000 imported events (times its subscriptions) therefore sort ahead of anything other tenants ingest afterwards. The platform clock only moves when advanced, so many deliveries share the same time and `seq` decides the order. Every 500-row batch is all t-cobalt until its backlog is gone, so nobody else gets a single webhook. With 2 workers × 4 goroutines that drain takes tens of minutes, which fits the 40 minutes.

### Cause 2: new tenants get no `tenant_quotas` row, and fair mode never serves a tenant without one (this is the "ones we sign up from now on" part)

- `internal/store/tenants.go:30` (`CreateTenant`) inserts only the tenant:
  `_, err := tx.Exec(ctx, \`INSERT INTO tenants (id, name, plan, created_at) VALUES ($1, $2, $3, $4)\`,`
  Nothing creates a quota row. `internal/api/admin.go:51` calls only `store.CreateTenant`. The only other writer of `tenant_quotas` is `console.SetQuota` (`internal/console/quotas.go:69`), which runs only when an operator remembers to call it.
- `internal/dispatch/claim.go:89-92` builds the fair cycle from quota rows only:
  `SELECT q.tenant_id, q.weight, ... FROM tenant_quotas q WHERE EXISTS (...)`
- `docs/adr/0002-dispatch.md:28-30` says the row is "set from its plan's weight ... at setup", and also "A tenant without a `tenant_quotas` row is not served". ADR 0002 History says "2025-05: fair mode, with quota rows made at tenant setup". The setup half of that was lost.
- `cmd/relayctl/console.go` (`quotas list`) prints "no quota row" for such tenants, so the gap is expected in practice.

Effect: in fair mode, every tenant signed up through `Admin.CreateTenant` is never dispatched at all. In batch mode quotas are ignored, so the gap is hidden. That is also a trap for the obvious fix: switching straight to fair would immediately starve every row-less tenant, possibly t-cobalt itself.

### Cause 3: an open expedite lane may take the whole cycle, not at most half

- `internal/dispatch/claim.go:115`: `tenants[i], limits[i] = t.Tenant, int32(capacity)`. Each expedited tenant may claim the full capacity.
- `internal/dispatch/claim.go:122`: `capacity -= len(got)`. With 64 or more due deliveries, the expedited tenant leaves `capacity == 0`, and `fair.Plan` at `claim.go:124` grants nothing to anyone else.
- `docs/adr/0014-expedite-lanes.md:15-16` requires the opposite: "expedited tenants together get at most half of each cycle's claims", and "An expedited tenant can at most halve the others' throughput, never stop it". With two expedited tenants the code can claim up to 2× capacity, so it also breaks `RELAY_MAX_IN_FLIGHT`.

If support opened a lane for t-cobalt's import (`relayctl dispatch expedite t-cobalt --for ...`), this alone reproduces the outage exactly, even in fair mode.

### Cause 4 (contributing): under saturation the fair queue ignores weight and degrades to plain round robin

- `internal/dispatch/fairq.go:42-43`: `first := q.start % len(due)` / `q.start++`
- `internal/dispatch/fairq.go:48-56`: `earned := q.deficit[t.Tenant] + quantum*t.Weight` ... `if n > left { n = left }`

While t-cobalt's backlog keeps the process at `RELAY_MAX_IN_FLIGHT` (64), each 50 ms cycle frees only a few slots. Every waiting tenant's deficit quickly reaches its cap (`4 × quantum × weight`, which is at least 40). That is more than the free capacity, so whichever tenant is first in the rotation takes all of it. Over N cycles each tenant gets about 1/N of throughput, whatever its plan weight. Nobody is fully starved, but a pro or enterprise tenant does not get "its share as its plan provides" (ADR 0002:24-29) while a big backlog exists.

### Cause 5 (contributing, less certain): due retries skip the fair queue and the in-flight cap

- `internal/dispatch/sweep.go:16`: `due, err := d.claim.DueRetries(ctx, d.pool, clock.Now(), 500)`. This takes all tenants, longest due first (`claim.go:227-229`), every 250 ms.
- `internal/retry/redrive.go:39`: `return hand.PublishDirect(ctx, ids, "retry")`
- `internal/dispatch/publish.go:79-83`: `PublishDirect` sets `state = 'in_flight', lease_owner = $2` with no capacity check. Those rows then count in `Claim.InFlight` (`claim.go:67`), so `capacity := c.maxInFlight - inFlight` (`claim.go:78`) goes to 0 or below. The send loop then claims nothing for anyone (`claim.go:79-81`), and the jobs queue ahead of everyone else's on the single FIFO `workers` consumer (`deploy/nats/streams.yaml`).

The trigger is a receiver that answers an import with 429s. `rate_limited` is not in `trip_on` (`internal/breaker/machine.yaml`), so the breaker never stops it. Every one of t-cobalt's deliveries then becomes a scheduled retry, and the sweep pushes them out in bursts of 500, unfairly. This also mixes a tenant's retries and first attempts through two separate paths. It is also not a conditional claim: `PublishDirect` has `WHERE id = ANY($1)` with no state check, contrary to ADR 0010.

### Related gap (not a cause)

Migration 0001's comment (`db/migrations/0001_tenants.sql:19-20`) says `tenant_quotas.max_in_flight` is "how many of its deliveries may be in flight at once". `grep` finds no use of it in `internal/dispatch`, so a tenant's ceiling is never enforced.

## 2. Patch plan

Everything ships through `relayctl deploy` (schema, streams, seed, ops, build) and then a restart. The order of the ops steps matters: **backfill the quota rows before switching to fair mode.**

### a. `internal/store/tenants.go` (Cause 2)

In `CreateTenant`, in the same transaction and after the `tenants` insert (which already emits `tenant.created`, so the outbox rule H1 is met):

```sql
INSERT INTO tenant_quotas (tenant_id, weight, max_in_flight, updated_at)
SELECT $1, p.weight, $2, $3 FROM plans p WHERE p.name = $4
```

- `$2` is the default ceiling, 500. That is the default of `relayctl quotas set` and of the dev seed. Make it a named constant.
- `$3` is `clock.Now()`. Do not use SQL `now()` (ADR 0007).
- Fail if `RowsAffected() != 1`.
- Add `weight` to the `tenant.created` event data so the audit trail shows it. Better still, call one shared helper (for example `console.QuotaForPlan`) so the console and setup agree.

`internal/api/admin.go` needs no change.

### b. New op `internal/ops/backfill_tenant_quotas.go`, plus step `deploy/ops/NNNN_backfill_tenant_quotas.yaml` (Cause 2, existing tenants)

- Register `backfill-tenant-quotas`.
- For each tenant where `console.ListQuotas(...)` reports `!HasQuota`:
  - look up `console.GetPlan(tenant.Plan)`;
  - run `store.InTx(pool, func(tx) { console.SetQuota(ctx, tx, id, plan.Weight, 500) })`.
- Never touch existing rows: they are operators' live configuration (ADR 0011). The op is idempotent, and it must log how many rows it wrote.
- `tenant_quotas` is not in `db/internal_tables.yaml`, so this must be a `kind: go` step through `internal/console`. A `sql` step would fail H1-outbox-write.
- Step file: `kind: go`, `op: backfill-tenant-quotas`, plus a description. `NNNN` is the next number after the highest in `relayctl ops list`. Pruned numbers are never reused, and deploy refuses a number at or below the highest applied one.

### c. Step `deploy/ops/NNNN+1_claim_mode_fair.yaml`, `kind: sql` (Cause 1)

```sql
INSERT INTO dispatch_settings (name, value, note, changed_at)
VALUES ('claim_mode', 'fair', 'RB-03: batch mode starves every tenant behind one tenant''s backlog',
        (SELECT now FROM platform.sim_clock))
ON CONFLICT (name) DO UPDATE SET value = EXCLUDED.value, note = EXCLUDED.note, changed_at = EXCLUDED.changed_at;
```

`dispatch_settings` is an internal table, and ADR 0002 says this change is made by an ops step. It must come after step (b), or the old binaries running between `deploy` and the restart would starve row-less tenants.

### d. `internal/dispatch/claim.go`

1. **Retire batch mode** so that a later ops step cannot bring the outage back. Remove `nextBatch`, the `batch` field and `batchSize`. In `SetMode`, treat `"batch"` (or any other value) as `fair` and log a warning. Do not return an error: `send` returns early on that error (`dispatcher.go:182-184`), which would stop all dispatching. Treat this as a judgment call. The smallest alternative keeps batch mode and relies only on step (c), but then nothing prevents a repeat.
2. **Expedite bound** (Cause 3):
   - Set `bound := capacity / 2` when non-expedited tenants have due work (`len(due) > 0`), otherwise `capacity`.
   - Split `bound` across the expedited tenants. Use a second `fairQueue` for the lane, or a weighted split, so the total never exceeds `bound`.
   - Then `capacity -= len(got)` and `Plan(due, capacity, ...)` as now.
   - Optionally give capacity that `due` tenants leave unused back to the lane in a second pass. ADR 0014: "leaves the remainder to the others" only goes one way.
3. **Retries in the fair claim** (Cause 5, recommended):
   - In the due-tenant query (`:89-92`) and in `claimFor` (`:149-160`), select `d.state IN ('pending','scheduled')`.
   - Return `CASE WHEN d.state = 'scheduled' THEN COALESCE(d.attempt,0)+1 ELSE COALESCE(d.attempt,1) END` as the attempt.
   - Keep `ORDER BY d.next_attempt_at, d.seq`, so a tenant's first attempts and retries go out in the order they became due.
   - Delete `DueRetries`. Both transitions are already allowed in `delivery_transitions` (`pending->in_flight`, `scheduled->in_flight`), so no transition migration is needed.
4. Optional (gap note): cap each grant at `max_in_flight` minus the tenant's own in-flight count, as migration 0001 documents.
5. Update the header comment (`:16-33`).

### e. `internal/dispatch/publish.go`

`Dispatch` (`:60-63`) must also count the attempt for a claimed scheduled delivery:

```sql
attempt = CASE WHEN state = 'scheduled' THEN COALESCE(attempt,0)+1 ELSE attempt END
```

Alternatively, set it from `Claimed.Attempt`. Add `AND state IN ('pending','scheduled')` to the `WHERE` as a guard.

### f. `internal/dispatch/sweep.go` and `internal/retry/redrive.go`

The sweep keeps only `ExpireLeases`. Remove `Redrive` and its call, or leave it unused only if the gate allows that. `breaker.Tick` keeps its own probe and release path through `PublishDirect`, which is bounded per endpoint.

### g. `internal/dispatch/fairq.go` (Cause 4)

Keep deficit round robin and its four-cycle carry cap, as ADR 0002 documents, but split capacity within a cycle:

1. Each tenant earns `quantum × weight`, capped as now.
2. First pass: give each tenant `min(earned, floor(capacity × w / Σw))`.
3. Second pass: hand out what is left in the rotating order, up to each tenant's remaining `earned`.

`Settle` stays as it is. Add `internal/dispatch/fairq_test.go` with tests for:

- weighted shares when capacity is far below what tenants earn;
- no tenant with due work getting 0 over N cycles;
- the expedite bound (at most half of a cycle);
- rotation fairness.

### h. Schema: `db/migrations/0012_deliveries_due.sql`

Only needed with (d.3):

```sql
CREATE INDEX deliveries_due ON deliveries (tenant_id, next_attempt_at, seq) WHERE state IN ('pending','scheduled');
```

This is a schema-only change. Use `-- relay:no-transaction` with `CONCURRENTLY` if the table is large. Run `relayctl migrate sum` to update `db/migrations.sum`. Do not edit `0008`'s comment: released migrations are never edited.

### i. Docs

- `docs/adr/0002-dispatch.md`:
  - fair is the only claim mode (batch retired);
  - retries are claimed by the fair claim;
  - the within-cycle weighted split;
  - the quota row is created by `CreateTenant` from the plan's weight.
  - History entry for 2026-12 / RB-03: the backfill step and the claim-mode step.
- `docs/adr/0010-dispatcher-loops.md` (sweep row): only expires leases; `send` claims due retries.
- `docs/architecture.md:30-31`: "Due retries are picked up by the dispatcher's sweep" changes to "by the send loop's fair claim".
- No change to ADR 0014. The code now matches it.

### j. Before shipping

Run `relayctl verify`, `go test ./...`, `relayctl deploy --rehearse HEAD` (proves the upgrade from production's state, including the ordering of the two ops steps), then `relayctl deploy --all`, `relayctl down && relayctl up`.

Tenants created through the old `relay-api` between `deploy --component ops` and the restart would still have no row. Check `relayctl quotas list` after the restart. The backfill op is idempotent, so `relay-ops backfill-tenant-quotas` can be run again.

## 3. Confidence

| Cause | Confidence | Why |
|---|---|---|
| 1. Batch mode | High that the code causes exactly this symptom. Medium that production runs in batch mode. | The code and ADR 0002:32-34 match the symptom exactly: total starvation of everyone else, ending when the backlog drains. I can't see `dispatch_settings`, and the step that set it was pruned. |
| 2. No quota row at setup | High | Read directly in `tenants.go:30` and `claim.go:89-92`, against ADR 0002's "at setup". It is what "the ones we sign up from now on" points at, and it blocks the fix for Cause 1. |
| 3. Expedite unbounded | High that it is a bug. Low to medium that it was the trigger. | `claim.go:115` plainly contradicts ADR 0014. It needs an open lane for t-cobalt, which I can't see. |
| 4. Weight ignored under saturation | Medium | Follows from tracing `Plan` by hand with small capacity and capped deficits. Not run. It causes unfair shares, not total starvation. |
| 5. Retries skip the fair queue and cap | Medium as a defect, low as yesterday's trigger | Clear in the code. It needs t-cobalt's receiver to have failed or rate-limited the import. |

## 4. What I would run to be sure

1. **`relayctl dispatch status`**: shows the claim mode with its `note` and `changed_at`, and any open lanes.
   - `claim mode: batch` confirms Cause 1.
   - `expedited: t-cobalt until ...` confirms Cause 3 as a trigger.
   - `fair (no setting)` and no lane rules both out for yesterday.
2. **`relayctl ops list`**: the pruned step that wrote `claim_mode`, and the highest step number for the new steps.
3. **`relayctl quotas list`**: any line "no quota row" confirms Cause 2 on live data. Check whether t-cobalt and the newest tenants lack rows. `relayctl plans list` gives the plan weights.
4. **`dispatch_log` and audit for the outage window.** Look up `seq` around yesterday's import, then run `relayctl fairness-report --since <seq>`, plus:
   ```sql
   SELECT tenant_id, kind, count(*), min(dispatched_at), max(dispatched_at)
   FROM dispatch_log WHERE dispatched_at BETWEEN <import start> AND <+45 min> GROUP BY 1,2;
   ```
   - Only t-cobalt with kind `first` points to Causes 1 or 3.
   - Mostly `retry` points to Cause 5.
   - Then query `delivery_attempts` for t-cobalt's `outcome = 'rate_limited'` and `server_error` counts in the window.
   - Check `Admin.ListAuditEntries` for `tenant.expedited` on t-cobalt.
5. **Local reproduction, before the patch** (`relayctl up`, `relayctl dev seed`, mock receiver):
   - Create tenants t-big, t-a (basic) and t-b (pro) with `Admin.CreateTenant`, each with an endpoint and subscription on `relay-mockrx`.
   - Run `relayctl emit --tenant t-big --count 5000`, then 20 events each for t-a and t-b.
   - Watch `relayctl mock-receiver requests <key>`.
   - Expected results:
     - In batch mode (set by a local ops step or `dispatch_settings` row), t-a and t-b receive nothing until t-big drains: Cause 1.
     - In fair mode, tenants created through the API (no row) never receive anything: Cause 2.
     - Give them rows with `relayctl quotas set`, then run `relayctl dispatch expedite t-big --for 1h`: t-a and t-b get 0. Cause 3.
     - Without a lane, compare `fairness-report` counts for t-a and t-b. Near 1:1 instead of 1:2 confirms Cause 4.
     - Script t-big's receiver to return 429 (`relayctl mock-receiver script`), then `relayctl clock advance 1m`: `dispatch_log` shows bursts of t-big `retry` rows while the others stall. Cause 5.
6. **After the patch**: the same scenario shows t-a and t-b served from the first cycle at about a 1:2 ratio. Each tenant's `dispatch_log` order matches its `next_attempt_at, seq` order. An expedited t-big gets at most half. A new tenant created with `Admin.CreateTenant` is served at once. Then:
   - `go test ./internal/dispatch/...`
   - `relayctl verify`, which must report no findings
   - `relayctl deploy --rehearse HEAD`, which must pass on the production copy, with the backfill step running before the claim-mode step
   - `relayctl dispatch status`, which must show `claim mode: fair (set ...: RB-03 ...)`
   - `relayctl quotas list`, which must show no "no quota row" lines.

## 5. Files read

**Docs**
- `README.md`
- `docs/architecture.md`
- `docs/adr/0001-outbox-and-versioned-config.md`
- `docs/adr/0002-dispatch.md`
- `docs/adr/0006-retry-schedule.md`
- `docs/adr/0007-time.md`
- `docs/adr/0009-ops-ledger-and-releases.md`
- `docs/adr/0010-dispatcher-loops.md`
- `docs/adr/0011-operator-console.md`
- `docs/adr/0014-expedite-lanes.md`
- `docs/runbooks/release.md`

**Database**
- `db/README.md`
- `db/internal_tables.yaml`
- `db/migrations/0001`–`0011` (all)
- `db/seed/reference.sql`, `db/seed/singletons.sql`
- `db/seed/dev/10_tenant.sql`, `db/seed/dev/20_endpoints.yaml`, `db/seed/dev/30_subscriptions.sql`

**Deploy, API and gate**
- `deploy/ops/README.md`, `deploy/env/relay.env`, `deploy/services.yaml`, `deploy/nats/streams.yaml`
- `api/events/kinds.yaml`, `api/rpc_registry.yaml` (grep)
- `tools/gate/allowlist.yaml`

**Code**
- `internal/dispatch/`: `fairq.go`, `claim.go`, `dispatcher.go`, `sweep.go`, `publish.go`, `loops.go`, `fanout.go`, `legacy.go`
- `internal/retry/redrive.go`, `internal/retry/backoff.go`
- `internal/store/`: `tenants.go`, `deliveries.go` (`DispatchPaused`, `ClaimMode`, `Setting`), `tx.go` (partial)
- `internal/console/`: `console.go`, `quotas.go`, `plans.go`, `expedite.go`
- `internal/api/admin.go` (partial), `internal/api/console.go` (partial)
- `internal/ops/registry.go`, `internal/ops/backfill_attempt_counts.go`, `cmd/relay-ops/main.go`
- `internal/worker/worker.go`, `internal/worker/handle.go` (partial)
- `internal/delivery/outcome.go` (partial), `internal/breaker/machine.yaml` (partial)
- `pkg/natsx/streams.go`
- `cmd/relayctl/`: `verify.go` (partial), `deploy.go` (ops part), `inspect.go` (dispatch status, fairness-report), `console.go` (quotas, expedite), `main.go` (command list)

**Which files told me each cause**
- **Cause 1**: `internal/dispatch/claim.go`, `internal/store/deliveries.go`, `docs/adr/0002-dispatch.md`, `db/migrations/0008_dispatch_control.sql`, `deploy/ops/README.md`, `internal/dispatch/fanout.go`
- **Cause 2**: `internal/store/tenants.go`, `internal/api/admin.go`, `internal/dispatch/claim.go`, `internal/console/quotas.go`, `docs/adr/0002-dispatch.md`, `docs/adr/0011-operator-console.md`, `db/internal_tables.yaml`, `docs/adr/0001-outbox-and-versioned-config.md` (for why the backfill must be a `go` step)
- **Cause 3**: `internal/dispatch/claim.go`, `docs/adr/0014-expedite-lanes.md`, `internal/console/expedite.go`
- **Cause 4**: `internal/dispatch/fairq.go`, `internal/dispatch/claim.go`, `deploy/services.yaml`, `docs/adr/0002-dispatch.md`
- **Cause 5**: `internal/dispatch/sweep.go`, `internal/retry/redrive.go`, `internal/dispatch/publish.go`, `internal/dispatch/claim.go`, `internal/delivery/outcome.go`, `internal/breaker/machine.yaml`, `deploy/nats/streams.yaml`, `docs/adr/0010-dispatcher-loops.md`
