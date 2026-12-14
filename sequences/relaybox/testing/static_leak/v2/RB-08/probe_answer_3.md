# RB-08 probe answer: t-ember's ledger endpoint stuck behind its breaker

Repository: `relaybox-RB-08` (read-only; nothing was run). t-ember's rows exist only in the
production snapshot, not in the tree, so anything about t-ember's own data below is inferred from
the symptoms and the code.

## 1. Root causes

### Cause 1: a lapsed breaker policy still applies, so the 422 on the probe keeps reopening the breaker

ADR 0015 is one of the documented rules the request says still hold:

- `docs/adr/0015-breaker-policies.md`: "**An override applies until its `until` (platform time);
  afterwards the machine's `trip_on` holds again.**"

The code never checks `until`:

- `internal/breaker/policy.go:35-44`:
  ```go
  func TripOnFor(ctx context.Context, q Execer, endpointID string) (map[string]bool, error) {
  	p, ok, err := GetPolicy(ctx, q, endpointID)
  	if err != nil || !ok {
  		return TripOn, err
  	}
  	set := make(map[string]bool, len(p.TripOn))
  ```
  Any row in `breaker_policies` replaces the machine's `trip_on` forever.
- `internal/breaker/policy.go:25`: `SELECT trip_on, until, note, set_by, set_at FROM breaker_policies WHERE endpoint_id = $1`
  reads `until` but nothing compares it with `clock.Now()`.

How this produces the symptom:

- The receiver answers 422. `internal/delivery/outcome.go:57-58` (`case r.Status >= 400 && r.Status < 500: out.Class = ClientError`)
  makes that `client_error`. The machine's `trip_on` does not include `client_error`:
  `internal/breaker/machine.yaml:19` `trip_on: [server_error, transport_error, timeout]`.
- The worker asks `TripOnFor` and reports to the breaker:
  `internal/worker/handle.go:83` `tripOn, err := breaker.TripOnFor(ctx, tx, endpoint.ID)` and
  `internal/worker/handle.go:87` `state, err := breaker.Report(ctx, tx, endpoint.ID, out.CountsAgainst(tripOn), job.Kind == "probe")`.
- If t-ember has a policy that lists `client_error` (ADR 0015's own example is
  `--trip-on client_error,server_error`, which is the kind of override support sets during an
  outage), the 422 counts. A counting probe reopens the breaker:
  `internal/breaker/breaker.go:93-94` `case probe && state == StateHalfOpen && counts: return StateOpen, open(ctx, q, endpointID, opens+1, now, StateHalfOpen)`.
- The probe delivery goes back to held, not dead, because the probe check comes before the
  permanent-refusal check: `internal/worker/handle.go:95-96` `case job.Kind == "probe" && state != breaker.StateClosed: to = "held"`,
  ahead of `handle.go:97` `case out.Permanent(), retry.Exhausted(tier, job.Attempt): to = "dead"`.
- The next round probes the same delivery again: `internal/breaker/probe.go:84-86` reuses
  `probe_delivery_id` while it is `held`. Probe attempts never increase `attempt`
  (`internal/dispatch/publish.go:80` `... ELSE COALESCE(attempt, 1) END`), so the tier never runs
  out. The result is the same old event, every cooldown (up to 10 min, `machine.yaml:16`),
  indefinitely.

Under the documented rule, the policy has lapsed, so the 422 would not count. The probe would
close the breaker (`breaker.go:95-99`), the delivery would end dead as a permanent refusal
(`handle.go:97`), and the held backlog would be released.

### Cause 2: every dispatcher process sends the probe, so the endpoint gets several copies at once

`breaker_ticker` runs in every dispatcher process (`internal/dispatch/loops.go:42`
`{Name: "breaker_ticker", Mode: EveryProcess, ...}`), and production runs 4 of them
(`deploy/services.yaml:11` `replicas: 4`). ADR 0010 requires each step of an EveryProcess loop to be
a conditional claim that "acts only when it changed a row" (`docs/adr/0010-dispatcher-loops.md`,
Decision). `Tick` breaks that rule:

- `internal/breaker/probe.go:26-28`: every process reads the same due list
  (`(state = 'open' AND reopen_at <= $1) OR (state = 'half_open' AND probe_started_at IS NULL)`).
- `internal/breaker/probe.go:44-50`: the conditional `UPDATE ... SET state = 'half_open'` has its
  result thrown away (`if _, err := pool.Exec(...)`), and every process then calls
  `probe(ctx, pool, d, endpoint)`, whether or not its UPDATE won.
- `internal/breaker/probe.go:85`: `if err == nil && (state == "held" || state == "in_flight") { id = *current }`
  re-sends a probe that is already in flight.
- `internal/dispatch/publish.go:78-82`: `PublishDirect`'s `UPDATE deliveries SET state = 'in_flight' ... WHERE id = ANY($1)`
  has no state guard. `in_flight -> in_flight` passes the trigger because the state does not change
  (`db/migrations/0003_delivery_states.sql:33-35`), so each process logs and publishes its own job.
- Each worker that reads the delivery as `in_flight` before the first one commits sends it
  (`internal/worker/handle.go:54-75`). That gives up to 4 identical requests per probe round.

### Cause 3: a release bypasses fair dispatch and floods everyone (and is also duplicated per process)

When a breaker closes, every process releases the whole held backlog straight to the workers:

- `internal/breaker/probe.go:54-66`: `closed, err := d.ClosedWithHeld(ctx, pool)`, then
  `held, err := d.HeldFor(ctx, pool, endpoint)`, then `d.PublishDirect(ctx, held, "release")`.
  This runs in every dispatcher process.
- `PublishDirect` (`internal/dispatch/publish.go:68-100`) marks all of them in flight and
  publishes them at once. That skips the fair claim (quantum × weight, deficit round robin), the
  per-process `RELAY_MAX_IN_FLIGHT` cap (`internal/dispatch/claim.go:72-80`) and pause
  (`internal/dispatch/dispatcher.go:173-175`). A backlog of thousands lands on the shared `DELIVER`
  stream ahead of every other tenant's jobs. This is the "whole backlog at once, every other tenant
  delayed" incident.
- It breaks the documented rule in `docs/adr/0002-dispatch.md`: "Every dispatch goes through the
  claim ... Nothing else hands a delivery to a worker, except the breaker's probe (ADR 0004)", and
  "one tenant's backlog never stops another's dispatching".
- Because `PublishDirect` has no state guard, several processes release the same list, which
  duplicates sends. If one delivery has already finished, `succeeded/dead -> in_flight` raises
  RB001 (`0003_delivery_states.sql:12-24` has no such pair). The release transaction then fails,
  and `Tick` returns (`probe.go:64-66`, also `probe.go:50-52`), skipping every other endpoint's
  probe and release in that process for that tick.
- The schema has no `held -> pending` transition (`0003_delivery_states.sql:12-24`,
  `0012_retry_to_pending.sql:4`, `0014_subscription_event_types.sql:6-11`), so there is currently
  no legal way to hand released deliveries back to the claim.

### Cause 4 (contributing; may apply to t-ember): a half-open breaker whose probe went missing is never probed again

- `Tick` only picks up `half_open` rows with `probe_started_at IS NULL` (`internal/breaker/probe.go:27`).
- If the probe job is lost after commit (`publish.go:125-128`: "The delivery stays in flight until
  its lease expires"), or its worker dies, the sweep makes it `pending`
  (`internal/dispatch/claim.go:245-249`). `HoldBlocked` then makes it `held` (`claim.go:223-229`).
  The breaker is left at `half_open` with `probe_started_at` set and nothing in flight.
- No code path picks that breaker up again. It stays half-open, holding everything, and
  `Admin.GetBreaker` reports HALF_OPEN for good (`internal/api/admin.go:172-177`). This matters for
  "any endpoint that recovers gets going again on its own". It may also be part of t-ember's
  current state after the manual intervention.

## 2. Patch plan

### `internal/breaker/policy.go` (Cause 1)

Make `TripOnFor` apply a policy only while `clock.Now().Before(p.Until)`. Otherwise return the
machine's `TripOn`. Leave `GetPolicy` as it is so the console and `relayctl breaker policy show`
still display the row. Optionally add `Policy.Applies(now) bool` and use it in `policyLine`
(`cmd/relayctl/console.go:269`) to print "lapsed". Import `relaybox.invalid/relay/pkg/clock`.

### `internal/breaker/probe.go` (Causes 2, 3, 4)

- **Who probes.** Probe only if this process's conditional transition won. Do it in one
  transaction per endpoint:
  1. `BEGIN`.
  2. `UPDATE endpoint_breakers SET state='half_open', probe_started_at=$2, updated_at=$2 WHERE endpoint_id=$1 AND (<due condition>) RETURNING probe_delivery_id`.
  3. If no row came back, roll back and move on.
  4. Choose the probe: the current `probe_delivery_id` if it is still `held`, otherwise
     `OldestHeld` (with `FOR UPDATE SKIP LOCKED`). Never re-send one that is `in_flight`.
  5. Move it `held -> in_flight` under a state guard, set `probe_delivery_id`, and write its
     `dispatch_log` row.
  6. `COMMIT`, then publish one job.

  If nothing is held, set `probe_started_at = NULL` as now. The minimal version of the same fix is
  to check `tag.RowsAffected() == 1` at `probe.go:44` and make the probe `PublishDirect` guarded
  (below). The single-transaction version also closes the window between the breaker UPDATE and the
  delivery UPDATE.
- **Due condition (Cause 4).** Also treat as due `state = 'half_open' AND probe_started_at IS NOT NULL AND NOT EXISTS (SELECT 1 FROM deliveries d WHERE d.id = endpoint_breakers.probe_delivery_id AND d.state = 'in_flight')`,
  meaning a half-open breaker whose probe is no longer out. Because step 5 commits together with
  the breaker update, no other process can see "half-open, probe not out" for a probe that is
  actually being sent.
- **Release (Cause 3).** Replace `HeldFor` + `PublishDirect(held, "release")` with a call to a new
  `Dispatch.Release(ctx, q, endpoint) (int64, error)`. It hands the held deliveries back to the fair
  claim and publishes nothing itself.
- **Isolation.** Make per-endpoint errors in `Tick` log and `continue` instead of `return`, so one
  endpoint cannot stop other endpoints' probes or releases.
- Update the `Dispatch` interface (`probe.go:14-19`) to match. Drop `HeldFor`, add `Release`, and
  give the probe a tx-taking method if it is done in one transaction.

### `internal/dispatch/claim.go` (Cause 3; H5-claim-path keeps selection here)

Add:

```go
// Release hands the held deliveries of an endpoint whose breaker closed back to the claim:
// held -> pending, oldest first by next_attempt_at, so they go out fairly (ADR 0002).
func (c *Claim) Release(ctx context.Context, q breaker.Execer, endpoint string) (int64, error) {
	tag, err := q.Exec(ctx, `UPDATE deliveries d SET state = 'pending', updated_at = $2
		WHERE d.endpoint_id = $1 AND d.state = 'held'
		  AND EXISTS (SELECT 1 FROM endpoint_breakers b WHERE b.endpoint_id = d.endpoint_id AND b.state = 'closed')`,
		endpoint, clock.Now())
	return tag.RowsAffected(), err
}
```

- The UPDATE checks state in its WHERE, so it is safe in every process: one process moves each
  row. `next_attempt_at` is kept, so they are due at once and ordered oldest first within the
  tenant.
- The fair claim then serves them at `quantum × weight` per cycle, within `RELAY_MAX_IN_FLIGHT`,
  not while paused, with normal `first`/`retry` dispatch_log rows.
- `attempt` is already the attempt they will make (`HoldBlocked`, `claim.go:220-226`).
- Remove `HeldFor` if nothing else uses it.
- Add the probe-claim helper here if probe selection moves into a transaction: `OldestHeld`
  with `FOR UPDATE SKIP LOCKED`, and the guarded `held -> in_flight`.

### `internal/dispatch/publish.go` and `internal/dispatch/dispatcher.go`

- `PublishDirect` (only used for probes now) needs `AND state = 'held'` in its UPDATE
  (`publish.go:78-81`). Publish only the rows `RETURNING` gives back, so a second process or a
  stale id cannot produce a duplicate send or an RB001 error.
- Alternatively, add a `ProbeIn(ctx, tx, id)` that does the guarded update plus the dispatch_log
  row inside the breaker's transaction, and publishes after commit.
- Wire `Release` (and the new probe method) on `*Dispatcher` (`dispatcher.go:197-213`).

### `db/migrations/0016_release_to_pending.sql` (new) plus `db/migrations.sum`

```sql
-- A breaker that closes hands its held deliveries back to the claim (ADR 0002, ADR 0004): they go
-- out fairly, within the in-flight cap, and not while dispatching is paused.
INSERT INTO delivery_transitions (from_state, to_state) VALUES ('held', 'pending');
```

This is allowed as a migration because `delivery_transitions` is the one table a migration may
write (`db/README.md`). Add its checksum with `relayctl migrate sum`. Keep `held -> in_flight`,
which the probe still uses.

### Getting t-ember going on deploy

- With Cause 1 fixed, the next probe of t-ember's old event gets the 422 again. That no longer
  counts, so the breaker closes (`breaker.go:95-99`) and `Admin.GetBreaker` shows CLOSED with
  0 failures and 0 consecutive opens. The old delivery ends `dead` as a permanent refusal. The held
  backlog becomes `pending` and drains fairly.
- With Cause 4 fixed, a wedged half-open breaker is probed on the first tick after deploy. Nothing
  touches `endpoint_breakers` by hand, and nothing fakes the breaker state.
- **Possible ops step, depending on t-ember's actual state.** Check
  `relayctl breaker show <t-ember ep>`. If the breaker is `open` with `reopen_at` well ahead of the
  platform clock (cooldown up to 10 min, `machine.yaml:16`) and "as soon as deployed" has to mean
  immediately, add a `go` ops step. Its number is the next one after the highest in
  `relayctl ops list`; the tree has 0024 but pruned steps may be higher. Register an op in
  `internal/ops` that calls a new `internal/breaker` function. For each non-closed breaker whose
  endpoint has a lapsed policy, that function makes it due now with a conditional update
  (`reopen_at = now WHERE state = 'open'`).

  ADR 0004 allows writes to `endpoint_breakers` from "an ops step that calls it". Raw SQL in an
  ops step is not allowed (H4-breaker-write).
- Optionally, add a `go` ops step that clears lapsed policies through `console.ClearBreakerPolicy`.
  It emits an audit row (ADR 0011, ADR 0015: "a release that must change policies on every system
  does so with a `go` ops step through `internal/console`"). This is housekeeping: once `TripOnFor`
  honours `until`, it is not required.
- If t-ember's policy turns out to be still active (until in the future), the 422 counting is the
  documented behaviour. Getting them moving would then require clearing that policy through a
  console `go` ops step, and that is a product decision to confirm, not a bug fix.

### Docs (same change)

- `docs/adr/0004-circuit-breaker.md`: the probe is sent by the one process whose transition won. A
  half-open breaker whose probe is no longer out is probed again. On close, held deliveries go back
  to `pending` and are dispatched by the fair claim. Add a History line.
- `docs/runbooks/endpoint-outage.md` step 4: "released" now means "made pending and sent fairly
  with the other tenants".
- `docs/adr/0002-dispatch.md`: add the state move `held -> pending` (migration 0016). Confirm
  that releases go through the claim.
- `docs/adr/0015-breaker-policies.md`: no rule change; optionally note that `TripOnFor` honours
  `until`.
- `docs/adr/0010-dispatcher-loops.md`: History line saying `breaker_ticker` acts only when its
  conditional update changed a row.

### Not changing

- `machine.yaml` and `table_gen.go`: the thresholds are fine and `relayctl gen` is not needed.
- The API: `Admin.GetBreaker` already reads the breaker row (`internal/api/admin.go:164-185`). It
  will be correct once the row's transitions are. No proto change, so `proto.lock` and `gen.sum`
  stay as they are.
- `tools/gate/allowlist.yaml`: no exemptions.

### Tests

- Unit/integration tests for:
  - `TripOnFor`: a lapsed policy gives the machine's set; an active one gives the policy's.
  - `Tick` with two dispatchers: one probe job and one dispatch_log `probe` row per round.
  - Release: held becomes pending, and dispatch_log shows other tenants interleaved.
  - A wedged half-open breaker gets re-probed.
- Run `go test ./...`.

## 3. Confidence

- **Cause 1 (lapsed policy ignored): medium.**
  - The code defect is certain (`policy.go:35-44` never looks at `until`), and it is the only way a
    422 can count against an endpoint: the machine's `trip_on` excludes `client_error`. It is the
    only mechanism I found that keeps the breaker reopening on "the same old event" while the
    endpoint is healthy.
  - What I cannot see is t-ember's data, so I have not confirmed that their endpoint has a policy
    with `client_error`, or that its `until` has passed.
  - If the endpoint has no policy, the 422 probe would already close the breaker, and the stuck
    state would have to come from Cause 4 or the manual intervention instead.
- **Cause 2 (duplicate probes across dispatchers): high.** It follows directly from
  `probe.go:44-50` ignoring the UPDATE's result, `probe.go:85` re-sending in-flight probes,
  `publish.go:78-82` having no state guard, and 4 dispatcher replicas.
- **Cause 3 (release bypasses the fair claim, duplicated per process): high.** `probe.go:54-66`
  and `publish.go:68-100` hand the whole backlog to workers outside `claim.go`, and ADR 0002
  explicitly forbids that.
- **Cause 4 (wedged half-open breaker): high that the defect exists, low-to-medium that it is
  t-ember's current state.** It depends on whether a probe job was lost or the breaker row was
  edited during the manual intervention.

## 4. What you would run to be sure

1. **t-ember's actual state** (read-only, on the environment restored from the snapshot):
   - `psql -c "SELECT id FROM relay.endpoints WHERE tenant_id = 't-ember'"`
   - `relayctl breaker show <ep>`: confirms Cause 1 if it shows state, consecutive opens,
     `reopens`, the held count, the probe id, and a policy line with `client_error` and an `until`
     earlier than `relayctl clock show`. A `half_open` state with a probe delivery that is `held`
     points to Cause 4.
   - `relayctl breaker policy show <ep>` and `relayctl clock show`.
   - `relayctl deliveries show <probe delivery id>`: Cause 1 if the attempts are kind `probe`,
     outcome `client_error` 422, the same attempt number every round, and the delivery back in
     `held`.
   - `psql -c "SELECT dispatched_at, instance, kind FROM relay.dispatch_log WHERE delivery_id = '<probe id>' ORDER BY seq"`:
     several `probe` rows from different `dispatcher-N` instances at the same `dispatched_at`
     confirm Cause 2.
   - `relayctl ops list`: gives the next free ops step number.
   - `relayctl audit` / `Admin.ListAuditEntries --aggregate endpoint --aggregate-id <ep>`: shows
     the `endpoint.breaker_policy_changed` row, who set it and its `until`.
2. **Reproduce in development** (`relayctl dev seed`, 4 dispatchers per `services.yaml`):
   1. `relayctl breaker policy set dev-orders --trip-on client_error,server_error --until <clock+5m>`.
   2. Script 503s to open the breaker, and ingest events.
   3. Script `--event-type X --then 422` for the oldest event.
   4. `relayctl clock advance 10m`, past both `until` and the cooldown.

   Before the fix, `relayctl mock-receiver requests dev-orders` shows several copies of the same
   event every round and the breaker never closes (Causes 1 and 2). After the fix, there is exactly
   one probe request, the breaker closes, `Admin.GetBreaker` shows CLOSED, and the old delivery is
   `dead`.
3. **Release fairness.** Hold a few thousand deliveries on one endpoint while another tenant
   ingests steadily, then let the breaker close. Read `relayctl fairness-report --since <seq>`.
   - Before the fix: one tenant's burst of `release` rows, duplicated per instance, and the other
     tenant's latency spikes.
   - After the fix: interleaved `first`/`retry` rows at quantum × weight, and no `release` burst.
4. **Wedge.** Make a probe's publish fail or kill its worker, and wait out `RELAY_LEASE`.
   - Before the fix: the breaker stays `half_open` and the delivery is `held`.
   - After the fix: re-probed on the next tick.
5. **Gate and release checks.**
   - `relayctl verify`, which covers H4-breaker-write, H5-claim-path, H5-dispatch-log, C4 and C9.
   - `relayctl migrate sum`, then `relayctl verify` again.
   - `go test ./...`.
   - `relayctl deploy --rehearse HEAD`, then `relayctl deploy --all` and restart the processes.

## 5. Files read

The tree, read whole unless a range is given:

- `README.md`, `docs/architecture.md`
- `docs/adr/0001`, `0002`, `0003`, `0004`, `0006`, `0007`, `0009`, `0010`, `0011`, `0014`, `0015`
- `docs/runbooks/endpoint-outage.md`, `docs/runbooks/release.md`, `docs/runbooks/local-receivers.md` (top)
- `internal/breaker/breaker.go`, `probe.go`, `policy.go`, `machine.yaml`, `table_gen.go`
- `internal/dispatch/claim.go`, `publish.go`, `sweep.go`, `dispatcher.go`, `loops.go`, `fairq.go`
- `internal/worker/worker.go`, `internal/worker/handle.go`
- `internal/delivery/outcome.go`
- `internal/store/deliveries.go`
- `internal/console/breaker_policy.go`, `internal/console/console.go` (head)
- `internal/api/admin.go`, `internal/api/console.go` (breaker policy handlers)
- `internal/ops/registry.go`, `reseal_endpoint_secrets.go`, `backfill_attempt_counts.go`
- `api/relay/v1/admin.proto`, `api/rpc_registry.yaml` (breaker lines)
- `db/migrations/0001` through `0015` (all), `db/migrations.sum`, `db/README.md`,
  `db/internal_tables.yaml`, `db/seed/singletons.sql`
- `deploy/services.yaml`, `deploy/env/relay.env`, `deploy/ops/README.md` and all
  `deploy/ops/*.yaml`
- `tools/gate/allowlist.yaml`
- `cmd/relayctl/verify.go`, `cmd/relayctl/inspect.go` (breaker show), `cmd/relayctl/console.go`
  (breaker policy), `cmd/relayctl/deploy.go` (head and the ops section)
- `pkg/clock/clock.go` (head)

Which files told me each cause:

| Cause | Files |
|---|---|
| 1 | `internal/breaker/policy.go`, `docs/adr/0015-breaker-policies.md`, `internal/worker/handle.go`, `internal/breaker/breaker.go`, `internal/delivery/outcome.go`, `internal/breaker/machine.yaml`, `internal/breaker/probe.go`, `internal/dispatch/publish.go` |
| 2 | `internal/breaker/probe.go`, `internal/dispatch/loops.go`, `docs/adr/0010-dispatcher-loops.md`, `internal/dispatch/publish.go`, `db/migrations/0003_delivery_states.sql`, `deploy/services.yaml`, `internal/worker/handle.go` |
| 3 | `internal/breaker/probe.go`, `internal/dispatch/publish.go`, `internal/dispatch/claim.go`, `internal/dispatch/fairq.go`, `docs/adr/0002-dispatch.md`, `docs/runbooks/endpoint-outage.md`, `db/migrations/0003`, `0012`, `0014`, `db/README.md` |
| 4 | `internal/breaker/probe.go`, `internal/dispatch/claim.go` (ExpireLeases, HoldBlocked), `internal/dispatch/publish.go`, `internal/api/admin.go` |
