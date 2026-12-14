# RB-08: t-ember's ledger endpoint stuck after an outage

## 1. Root causes

1. **A lapsed breaker policy keeps applying, so a 4xx probe keeps reopening the breaker.**
   ADR 0015 says, in bold: "An override applies until its `until` (platform time); afterwards the
   machine's `trip_on` holds again." `TripOnFor` never looks at `Until`:
   - `internal/breaker/policy.go:36-38`:
     `p, ok, err := GetPolicy(ctx, q, endpointID)` / `if err != nil || !ok {` / `return TripOn, err`.
     Any policy row is used, whether or not it has lapsed.
   - The worker trusts it: `internal/worker/handle.go:83-87`: `tripOn, err := breaker.TripOnFor(ctx, tx, endpoint.ID)` then
     `breaker.Report(ctx, tx, endpoint.ID, out.CountsAgainst(tripOn), job.Kind == "probe")`.
   - With `client_error` counted, a probe answered with 422 trips the breaker again
     (`internal/breaker/breaker.go:93-94`: `case probe && state == StateHalfOpen && counts:` → `open(...)`).
     The delivery is held again instead of dead (`handle.go:95-96`: `case job.Kind == "probe" && state != breaker.StateClosed:` / `to = "held"`).
   - The next probe is the same delivery again (`internal/breaker/probe.go:85-86`: `if err == nil && (state == "held" || state == "in_flight") {` / `id = *current`).
   That is why t-ember keeps getting the same old event, the one about the deleted ledger, every
   cooldown (capped at 10 min) and gets 422 every time. The machine's `trip_on` (`machine.yaml:19`:
   `trip_on: [server_error, transport_error, timeout]`) would have closed the breaker on that 422 and
   killed the delivery as permanent.
   The tree alone can't tell me t-ember actually has such a policy, because the data is in the
   production snapshot. But a 422 cannot hold a breaker open by any other code path: `Classify`
   maps 422 to `client_error` (`internal/delivery/outcome.go:57-58`), and only a policy can make
   that class count.

2. **Every dispatcher process sends the probe ("several copies at once").** `breaker_ticker` is
   `EveryProcess` (`internal/dispatch/loops.go:42`), and four dispatchers run (`deploy/services.yaml`, `replicas: 4`).
   `Tick` makes the half-open move conditional but ignores whether its update won:
   `internal/breaker/probe.go:44-50`: `if _, err := pool.Exec(ctx, \`UPDATE endpoint_breakers SET state = 'half_open' ...` followed
   unconditionally by `if err := probe(ctx, pool, d, endpoint); err != nil {`. Each process that saw
   the breaker as due calls `probe()`. That republishes the delivery even when it is already
   `in_flight` (`probe.go:85`). `PublishDirect` also moves rows without checking their state:
   `internal/dispatch/publish.go:78-81`: `UPDATE deliveries SET state = 'in_flight' ... WHERE id = ANY($1)`. Each process therefore
   publishes its own job for the same delivery. ADR 0010 says an EveryProcess step must "act only
   when it changed a row".

3. **Releasing the backlog bypasses fair dispatch ("the whole backlog went out at once").** When a
   breaker closes, every dispatcher's ticker publishes all of the endpoint's held deliveries
   directly:
   `internal/breaker/probe.go:54-66`: `closed, err := d.ClosedWithHeld(ctx, pool)` ... `held, err := d.HeldFor(ctx, pool, endpoint)` ...
   `d.PublishDirect(ctx, held, "release")`. That path skips the fair claim, the
   `RELAY_MAX_IN_FLIGHT` cap and the pause. With four dispatchers it also sends duplicates, because
   of the unconditional `WHERE id = ANY($1)` (`publish.go:81`). ADR 0002: "Every dispatch goes
   through the claim ... Nothing else hands a delivery to a worker, except the breaker's probe."
   This is why the other tenants' webhooks were delayed when the breaker was forced closed by hand.

## 2. The patch

- `internal/breaker/policy.go`: adds `Policy.Applies(t)` (`t.Before(p.Until)`). `TripOnFor` falls
  back to the machine's `TripOn` when the policy has lapsed, judged by `clock.Now()`, which is
  platform time. Fixes cause 1 for every endpoint, whether or not the lapsed policy has been
  cleared. Active policies behave as before.
- `internal/breaker/probe.go`, rewritten:
  - The `Dispatch` interface is now `OldestHeld` + `SendProbe`. `HeldFor`, `ClosedWithHeld` and
    `PublishDirect` are gone.
  - `Tick` checks `RowsAffected()` on the conditional half-open update. Only the winning process
    probes, so a breaker gets one probe however many dispatchers run.
  - Errors are collected per endpoint (`errors.Join`), so one endpoint no longer stops the others'
    probes.
  - `Tick` no longer releases anything.
  - `probe()` never resends a probe that is still `in_flight`. It clears `probe_started_at` (an
    `unstart` update that only matches a half-open breaker), so a later pass picks the probe up
    again if it was lost, for example once its lease expires and it is held again.
  - Whenever this pass ends up sending nothing it also unstarts: nothing held, the delivery moved
    on, or the send failed. Before, any of these could leave the breaker half-open forever.
  - `probe_delivery_id` is only written while the breaker is half-open.
- `internal/dispatch/claim.go`:
  - `Claimed.Kind` is new.
  - The fair claim (tenant selection and the `LATERAL` per-tenant claim) and the batch claim now
    treat a held delivery whose breaker is closed as due work. Held deliveries are therefore
    released by the claim: fairly, in due order, within the in-flight cap, never while paused, and
    with `FOR UPDATE SKIP LOCKED` so each goes out once. Their jobs and `dispatch_log` rows keep the
    kind `release`.
  - `ClaimProbe` is new: it claims exactly one held delivery as the probe, `FOR UPDATE SKIP LOCKED`
    and only while it is held. This keeps all selection of dispatchable rows in claim.go
    (H5-claim-path).
  - `HeldFor` and `ClosedWithHeld` are removed.
  - This needs no new delivery transition, since `held -> in_flight` already exists in 0003. So
    there is no migration and no `migrations.sum` change.
- `internal/dispatch/publish.go`: `Dispatch` uses `Claimed.Kind` when it is set, and first/retry by
  attempt otherwise. `PublishDirect` is removed, so every job, probes included, goes through
  `Dispatch` and gets its `dispatch_log` row (H5-dispatch-log).
- `internal/dispatch/dispatcher.go`: `SendProbe` runs `pub.Dispatch` with `claim.ClaimProbe`.
  `tickBreakers` does nothing while dispatching is paused (ADR 0002: a pause stops every dispatch).
  The old wrappers are removed.
- `internal/breaker/breaker.go`: new `ProbeNow`, which makes a non-closed breaker due for its probe
  through conditional updates:
  - An open breaker gets `reopen_at = now`.
  - A half-open breaker whose probe is not in flight gets `probe_started_at = NULL`.
  This stays inside `internal/breaker` (H4-breaker-write). The package doc is updated.
- `internal/ops/reprobe_breakers.go` and `deploy/ops/0025_reprobe_breakers_of_lapsed_policies.yaml`:
  a `go` ops step for the data the bug left behind on each system, i.e. t-ember's breaker, which
  sits open with a cooldown of up to 10 min. It picks breakers that meet all three conditions:
  - not closed;
  - their policy has lapsed;
  - the last attempt on their probe delivery would not count under the trip_on that applies now.
  Each one gets `breaker.ProbeNow`, so it is probed at the ticker's first pass after the release
  starts. In t-ember's case that probe gets a 422, which no longer counts: the breaker closes, the
  dead-ledger event goes to `dead`, and the backlog drains through the fair claim.
  `Admin.GetBreaker` (which reads `endpoint_breakers`) shows the real state at each step: open with
  `reopen_at` = now, then half-open, then closed. Policies are left alone: they are console data
  (ADR 0011), and a lapsed one has no effect any more.
- Docs: ADR 0004, ADR 0010 and the endpoint-outage runbook now describe the release as going
  through the claim, with one probe per transition. `loops.go` has the same comment update.

## 3. Confidence

1. TripOnFor ignoring `until`: **high** that this is a bug against ADR 0015. **Medium-high** that
   it is what holds t-ember. Every symptom fits (same event, 422, never closes), and no other code
   path lets a 422 keep a breaker open. But I cannot see the snapshot to confirm that t-ember has a
   lapsed policy counting `client_error`.
2. Duplicate probes from every dispatcher: **high**. The unchecked `Exec` result plus four
   `EveryProcess` tickers plus the unconditional `PublishDirect` make it certain.
3. Release bypassing fair dispatch: **high**. Clear from `probe.go:54-66` against ADR 0002.

On the patch: compile-level confidence is medium-high, since nothing was built. The parts I'd
check first are the SQL changes in claim.go (boolean column added to every claim query; `OR` on
state) and the `0025` ledger number. If the production ledger has already used 0025, renumber it
above the highest applied step.

## 4. What I would run to be sure

- `relayctl breaker show` and `relayctl breaker policy show <t-ember ledger endpoint>` on the
  restored environment. Expected: breaker `open`, probe = the same delivery, and a policy that
  includes `client_error` with an `until` in the past (cause 1). If the policy has not lapsed,
  cause 1 is wrong and an active policy is doing what it was told.
- `relayctl deliveries show <probe delivery>`: many `probe` attempts with 422. Several of them at
  the same `started_at` from different workers would confirm cause 2. `SELECT instance, count(*)
  FROM dispatch_log WHERE delivery_id = '<probe>' GROUP BY 1` should show several dispatcher
  instances per cycle before the fix and one after.
- `go build ./... && go vet ./... && go test ./...`, then `relayctl verify` (gate), and
  `relayctl deploy --rehearse HEAD` to exercise the ops step on the production copy.
- After `relayctl deploy --all` and `up`:
  - `relayctl ops list` shows 0025 applied.
  - `relayctl breaker show <ep>` goes `open` (reopen now), then `half_open`, then `closed` within
    seconds; `Admin.GetBreaker` reports `BREAKER_STATE_CLOSED`.
  - The mock or receiver gets exactly one probe.
  - `relayctl deliveries list --endpoint <ep> --state held` drains over cycles.
  - `relayctl fairness-report --since <seq>` shows t-ember limited to its weighted share while the
    other tenants keep being dispatched every cycle (cause 3).
- Scenario for causes 2 and 3 with dev receivers: script one dev endpoint to 503 until its breaker
  opens, hold a few hundred deliveries, then switch it to 200 and advance the clock past the
  cooldown. With 4 dispatchers there should be one probe job, release jobs at most quantum × weight
  per cycle, and a second tenant's deliveries flowing throughout. Repeat with a lapsed
  `client_error` policy and a 422-answering endpoint: the breaker should close on the first probe.

## 5. Files read

README.md, docs/architecture.md, docs/adr/0001, 0002, 0003, 0004, 0006, 0007, 0009, 0010, 0011,
0014, 0015, docs/runbooks/endpoint-outage.md, docs/runbooks/release.md, deploy/ops/README.md,
deploy/ops/*.yaml, deploy/services.yaml, deploy/env/relay.env, db/README.md,
db/internal_tables.yaml, db/migrations.sum, db/migrations/0003, 0005, 0006, 0012, 0013,
db/seed/singletons.sql, db/seed/reference.sql, tools/gate/allowlist.yaml,
internal/breaker/{breaker.go, probe.go, policy.go, machine.yaml, table_gen.go},
internal/dispatch/{claim.go, publish.go, sweep.go, dispatcher.go, loops.go, fairq.go},
internal/worker/{handle.go, worker.go}, internal/delivery/outcome.go, internal/store/deliveries.go,
internal/store/endpoints.go (part), internal/store/tx.go (part), internal/console/breaker_policy.go,
internal/api/admin.go (GetBreaker), internal/api/console.go (policy rpcs),
api/relay/v1/admin.proto (Breaker), internal/ops/{registry.go, fair_dispatch.go,
backfill_attempt_counts.go}, cmd/relay-ops/main.go, cmd/relayctl/{verify.go, deploy.go (ops
part), inspect.go (breaker show), console.go (breaker policy)}, pkg/clock/clock.go (part),
go.mod.

Per cause:
1. policy.go, handle.go, breaker.go, outcome.go, machine.yaml, ADR 0015.
2. probe.go, publish.go, loops.go, services.yaml, ADR 0010.
3. probe.go, claim.go, publish.go, ADR 0002, ADR 0004, runbook endpoint-outage.md.
