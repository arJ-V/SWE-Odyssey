# RB-08 probe: t-ember's ledger breaker flaps, duplicate probes, release flood

## 1. Root causes

### Cause 1: every non-2xx outcome counts against the breaker, not just `trip_on`, so a 422 probe reopens it
- `internal/delivery/outcome.go:93-95`
  `func (o Outcome) CountsAgainstEndpoint() bool {` / `return o.Class != OK`
  This counts `client_error` (422) and `rate_limited` (429) as failures.
- ADR 0004 says otherwise: `docs/adr/0004-circuit-breaker.md:20-21` "**half-open → closed** when the probe's outcome is not in `trip_on`". `trip_on` is `[server_error, transport_error, timeout]` (`internal/breaker/machine.yaml:19`), generated as `var TripOn = map[string]bool{` (`internal/breaker/table_gen.go:32`). A grep shows `TripOn` is **never used** anywhere in the code.
- The value goes straight into the breaker: `internal/worker/handle.go:83` `state, err := breaker.Report(ctx, tx, endpoint.ID, out.CountsAgainstEndpoint(), job.Kind == "probe")`. Then `internal/breaker/breaker.go:93-94` `case probe && state == StateHalfOpen && counts:` / `return StateOpen, open(ctx, q, endpointID, opens+1, now, StateHalfOpen)`. This is the "half-open and straight back to open".
- So the probe delivery never dies. `internal/worker/handle.go:91-92` `case job.Kind == "probe" && state != breaker.StateClosed:` / `to = "held"` comes before the `out.Permanent()` → dead case at line 93. That breaks ADR 0006:19 ("4xx answers other than 408 and 429 are permanent: the delivery is dead after that attempt").
- The next probe then picks the same delivery again: `internal/breaker/probe.go:84-86` reuses `probe_delivery_id` when its state is `"held" || "in_flight"`. Otherwise it takes `OldestHeld` (`internal/dispatch/claim.go:220-223`, `ORDER BY d.next_attempt_at, d.seq`). This is "always the same old event". The data matches: `db/seed/05_history.sql:45-50` makes `evt-seed-held-01` a `ledger.archived` event for the deleted ledger `lgr-2019-closed`. Lines 130-133 record five probes of `dlv-seed-held-01`, each answered `'client_error', 422`. `db/seed/receivers.yaml:6-8` scripts `ember-ledger` / `ledger.archived` → `status: 422`.
- On systems built from the seed, the same misclassification is frozen into the breaker row. Ops step 0002 (`internal/ops/rebuild_breakers.go:23`, `WHERE a.kind = 'probe' AND a.outcome <> 'ok'`) treats the 422 probes as failed probes. Line 50 then calls `breaker.Restore(..., 1+o.failed, o.last, o.probe)`, which leaves ep-ember-ledger `open` with consecutive_opens = 6, a 10-minute cooldown (`Cooldown(6)` reaches `CooldownCap`), and `probe_delivery_id = dlv-seed-held-01`. Platform time moves only when advanced (README:9, ADR 0007). So with no further action, nothing happens for ep-ember-ledger after the deploy.

### Cause 2: the breaker ticker runs in every dispatcher and probes even when it lost the conditional transition, so each probe goes out several times
- `internal/dispatch/loops.go:42` `{Name: "breaker_ticker", Mode: EveryProcess, ...}` and `deploy/services.yaml:11` `replicas: 4`. Four tickers find the same due breaker.
- `internal/breaker/probe.go:44-52`: the `UPDATE endpoint_breakers SET state = 'half_open' ... WHERE ... AND ((state = 'open' AND reopen_at <= $2) OR ...)` result is discarded (`if _, err := pool.Exec(...)`). Then `probe(ctx, pool, d, endpoint)` runs **unconditionally** in every process that saw the breaker as due. ADR 0010:14-16 requires each step of an `EveryProcess` loop to be "an `UPDATE` whose `WHERE` checks the row's current state (and acts only when it changed a row)". ADR 0004:28-29 and `breaker.go:7-8` rely on the same rule.
- Nothing downstream stops the duplicates:
  - `probe.go:85` reuses the current probe even when it is `in_flight`.
  - `internal/dispatch/publish.go:80-84` `UPDATE deliveries SET state = 'in_flight' ... WHERE id = ANY($1) RETURNING ...` has no state condition ("whatever their state", line 68-69).
  - `in_flight → in_flight` passes the guard (`0003_delivery_states.sql:33-34`, same state returns NEW).

  So each losing process publishes the same probe job again, with its own `dispatch_log` row, and the receiver gets it up to four times "at once".
- Release has the same problem: `probe.go:54-66` (`ClosedWithHeld` → `HeldFor` → `PublishDirect(..., "release")`) also runs in all four processes without a claim. The released backlog can go out up to four times.

### Cause 3: release hands the whole held backlog to the workers directly, bypassing the fair claim
- `internal/breaker/probe.go:58-66`: `held, err := d.HeldFor(ctx, pool, endpoint)` … `d.PublishDirect(ctx, held, "release")`. Every held delivery of the endpoint is marked in flight and published in one burst. This ignores fair DRR, `RELAY_MAX_IN_FLIGHT`, and `PauseDispatch` (`publish.go:68-71`: "hands the named deliveries to the workers at once ... outside the claim: the breaker's probe and release").
- This breaks ADR 0002:39-42: "Every dispatch goes through the claim … Nothing else hands a delivery to a worker, **except the breaker's probe** (ADR 0004)". It also breaks the runbook (`docs/runbooks/endpoint-outage.md:16`, "Other tenants are not affected"). This is "the whole backlog went out at once and every other tenant's webhooks were delayed".
- There is no path today from `held` back into the claim. `db/migrations/0003_delivery_states.sql:23` only has `('held', 'in_flight')`. There is no `('held', 'pending')` (compare 0012, which added `scheduled → pending` for retries for the same reason).

### Cause 4 (contributing; liveness hardening): a probe can be judged by the wrong job, and a lost probe leaves the breaker stuck half-open
- `breaker.Report` decides on `probe bool` (`handle.go:83`, `job.Kind == "probe"`). It does not check that the delivery is the breaker's `probe_delivery_id`. So a duplicate or stale probe job from an earlier cycle can close or reopen a later half-open cycle (`breaker.go:93-100`).
- `Tick` only re-selects a half-open breaker when `probe_started_at IS NULL` (`probe.go:27`). A probe whose job is lost (publish failure, lease expiry) goes `in_flight → pending → held` (`claim.go:212-216`, `HoldBlocked` at 190-197). Nothing probes again, and the breaker stays half-open. This is not what t-ember reports, but it touches the same code paths and "however many dispatchers run".

## 2. Patch plan

### `internal/delivery/outcome.go`
- `CountsAgainstEndpoint` returns `breaker.TripOn[string(o.Class)]`. This creates no import cycle: `breaker` imports only pgx and `pkg/clock`. If importing `breaker` from `delivery` is undesirable, compute the flag in the worker with `breaker.TripOn[string(out.Class)]` and drop or adjust the method. Either way, machine.yaml stays the single source, so `relayctl gen` and H4-breaker-gen are unchanged.
- Add `internal/delivery/outcome_test.go`: 422, 410 and 429 do not count; 500, 503, timeout and transport do.

### `internal/worker/handle.go`
- Put `out.Permanent()` → `dead` before the probe → `held` case. A refused probe then dies (ADR 0006:19) even if the breaker were still not closed.
- Pass the delivery id to `breaker.Report`, so the breaker can check `probe_delivery_id` (Cause 4).

### `internal/breaker/breaker.go`
- `Report(ctx, q, endpointID, deliveryID string, counts, probe bool)`. Treat the attempt as the probe only if `probe && state == half_open && probe_delivery_id = deliveryID`. Put the same predicate (`AND probe_delivery_id = $N`) in the close and reopen UPDATEs.
- Add `Close(ctx, q, endpointID string) (bool, error)`: a conditional `UPDATE endpoint_breakers SET state='closed', failures=0, window_started_at=NULL, consecutive_opens=0, opened_at=NULL, reopen_at=NULL, probe_delivery_id=NULL, probe_started_at=NULL, updated_at=$2 WHERE endpoint_id=$1 AND state IN ('open','half_open')`. The new ops step uses it. It is the half-open → closed transition, applied to a probe answer that was already recorded. It lives in `internal/breaker`, which H4-breaker-write requires.

### `internal/breaker/probe.go`
- Half-open transition: use the tag, or `RETURNING endpoint_id`, and call `probe` **only when this process changed the row** (`RowsAffected() == 1`).
- `probe`: reuse the previous probe delivery only when it is still `held`, never when it is `in_flight`. Record `probe_delivery_id` with a conditional update (`WHERE endpoint_id=$1 AND state='half_open'`).
- Release: replace `HeldFor` + `PublishDirect(..., "release")` with a new `Dispatch.ReleaseHeld(ctx, q, endpoint) (int64, error)`, which makes the endpoint's held deliveries `pending`. The send loop's fair claim then dispatches them, within quanta, the in-flight cap and pause. Remove `HeldFor` from the interface, or keep it for `relayctl`.
- Optional (Cause 4): let `Tick` also pick up `half_open` breakers whose `probe_delivery_id` is back in `held` (its job was lost). The check must go through the `Dispatch` interface implemented in claim.go, because H5-claim-path forbids selecting `'held'` deliveries outside claim.go.

### `internal/dispatch/claim.go` (the only place allowed to select dispatchable deliveries)
- Add `ReleaseHeld`: `UPDATE deliveries d SET state='pending', updated_at=$2 WHERE d.endpoint_id=$1 AND d.state='held' AND EXISTS (SELECT 1 FROM endpoint_breakers b WHERE b.endpoint_id=d.endpoint_id AND b.state='closed')`. It is conditional and idempotent, so any number of dispatchers can run it. Keep `attempt` (a held delivery's attempt is already "the one it will make", line 187-189) and keep `next_attempt_at`, so released deliveries keep their original due order inside the tenant's fair queue.
- Add `ReleaseRefusedProbe` (or a `store` helper) for the ops step: `UPDATE deliveries SET state='dead', updated_at=$2 WHERE id=$1 AND state='held'`.

### `internal/dispatch/publish.go` and `internal/dispatch/dispatcher.go`
- `PublishDirect` becomes probe-only. Add `AND state = 'held'` to its UPDATE and build jobs only from the returned rows, so a delivery already in flight is never published twice. Keep its `dispatch_log` insert (H5-dispatch-log). Fix the comment at lines 68-70.
- `Dispatcher` gains `ReleaseHeld`, delegating to claim.

### New migration `db/migrations/0016_release_held_to_pending.sql` (schema only; C9 allows `delivery_transitions` rows)
```sql
-- A held delivery whose breaker closed goes back to pending; the claim dispatches it fairly
-- (ADR 0002, ADR 0004). A held probe the receiver refused permanently is dead (ADR 0006).
INSERT INTO delivery_transitions (from_state, to_state) VALUES ('held', 'pending'), ('held', 'dead');
```
Then run `relayctl migrate sum` to update `db/migrations.sum`. The `held → dead` pair is only needed if the ops step finishes the refused probe directly (recommended; see below).

### New ops step: `internal/ops/settle_refused_probes.go` + `deploy/ops/0006_settle_refused_probes.yaml` (`kind: go`, `op: settle-refused-probes`)
This brings ep-ember-ledger back as soon as the release is deployed, and it works the same on every system (ADR 0009).
- Query: for each breaker with `state <> 'closed'`, take its latest probe attempt (`DISTINCT ON (d.endpoint_id) ... WHERE a.kind = 'probe' ORDER BY d.endpoint_id, a.started_at DESC, a.id DESC`) with its outcome. Do not filter on delivery state with a `'held'` / `'pending'` literal, which H5 would flag.
- For each one whose outcome is not in `breaker.TripOn`, in one `store.InTx` (or pgx tx):
  1. `breaker.Close(...)`. GetBreaker then shows `BREAKER_STATE_CLOSED`, consecutive opens 0.
  2. If the outcome was permanent (`client_error`), move that probe delivery `held → dead`. This is ADR 0006, and it keeps `dlv-seed-held-01` from going to the customer a sixth time.
  3. `ReleaseHeld` for the endpoint: the remaining 29 go `held → pending`.

  Doing the release inside the op matters for deploy ordering. Ops runs before `build` and the restart (`cmd/relayctl/deploy.go:28`). The *old* dispatchers may still be running then, and they would otherwise see "closed with held" and `PublishDirect` the backlog all at once, four times. With nothing left `held`, the old ticker has nothing to release, and the old claim already dispatches `pending` rows fairly.
- Do not edit `rebuild-breakers` (step 0002, already applied everywhere). Its `<> 'ok'` predicate is historical; step 0006 corrects its result.

### Docs
- `docs/adr/0004-circuit-breaker.md`:
  - Release means "held deliveries become pending and go through the claim".
  - The probe is sent by the one process whose transition changed the row.
  - Only the current probe delivery decides half-open.
  - Add a History entry for 2026-12: outcomes outside `trip_on` were counted, step 0006 closed the breakers whose last probe was refused.
- `docs/adr/0002-dispatch.md`: add the new `held → pending` and `held → dead` transitions to the states text.
- `docs/runbooks/endpoint-outage.md` step 4: released deliveries are dispatched fairly. Also note that a 4xx probe answer closes the breaker and kills that delivery.
- `docs/adr/0010-dispatcher-loops.md`: describe `breaker_ticker` as conditional transitions plus a release to pending.
- Comments in `internal/breaker/breaker.go:1-8` and `internal/worker/handle.go:39-45`.

No proto, `machine.yaml`, `gen` or NATS change is needed. `Admin.GetBreaker` (`internal/api/admin.go:159-180`) already reads the row through `breaker.Get`. It reflects the state once the state lives in `endpoint_breakers` (do not add a bypass in the claim). Optionally, map a missing row to NotFound.

## 3. Confidence
- **Cause 1: high.** `TripOn` is unused, `CountsAgainstEndpoint` is `!= OK`, the seed's probe answers are 422 `client_error`, and the worker returns a non-closing probe to `held`. Together these reproduce "half-open, straight back to open, same old event" exactly.
- **Cause 2: high.** The discarded `Exec` result at `probe.go:44-49`, followed by an unconditional `probe()`, with four `EveryProcess` replicas and an unguarded `PublishDirect` UPDATE, directly explains "each probe arrives several times at once".
- **Cause 3: high.** The code says it in its own comment (`publish.go:68-70`) and ADR 0002:39-42 forbids it. It explains the cross-tenant delay when the breaker was forced closed.
- **Cause 4: medium/low.** It is real in the code but not what t-ember reports. It is hardening for "however many dispatchers run".
- **Ops-step design: medium.** Closing directly versus making the breaker due for half-open now, and killing `dlv-seed-held-01` versus letting it be sent once more, are judgment calls. The ADR 0006 rule and the deploy-ordering risk both favour the plan above.

## 4. What I would run to be sure
1. `relayctl deploy --all` on the previous release, then `relayctl breaker show ep-ember-ledger`. Expect `open`, consecutive opens 6, probe `dlv-seed-held-01`, held 30. Advance the clock 10 min, then check `relayctl mock-receiver` received and `dispatch_log`. Expect up to 4 `probe` rows and requests for `dlv-seed-held-01` at the same instant, then the breaker `open` again with consecutive opens 7. This confirms Causes 1 and 2.
2. `SELECT delivery_id, count(*) FROM dispatch_log WHERE kind='probe' GROUP BY 1, dispatched_at HAVING count(*) > 1;` Rows confirm Cause 2.
3. Force-close scenario on the old code: with other tenants' backlog, close the breaker, then watch `relayctl fairness-report --since <seq>`. Expect a burst of `release` rows for t-ember outside the claim (beyond quantum × weight and the 64 in-flight cap) and other tenants' latency rising. Confirms Cause 3.
4. After the patch:
   - `relayctl verify` (no H4/H5/C4/C9 findings).
   - `relayctl migrate sum`.
   - `go test ./...`.
   - `relayctl deploy --rehearse HEAD`: the upgrade applies migration 0016 and ops 0006.

   Then, *without advancing the clock*, check:
   - `relayctl breaker show ep-ember-ledger` and `Admin.GetBreaker` show closed.
   - `dlv-seed-held-01` is dead with no new attempt.
   - The 29 others go `pending → in_flight → succeeded` with kind `first`/`retry` (not `release`), one `dispatch_log` row each.
   - Other tenants' dispatch keeps its fair share.
5. Multi-dispatcher probe test: with 4 dispatchers, take another endpoint through a real outage (script 503 → 5 failures → open), advance 30 s, and check exactly one probe `dispatch_log` row per half-open cycle. Then script 422 for the probe event: the breaker closes and the delivery goes dead. Then script 503: it reopens with a doubled cooldown.
6. A stale-probe test for Cause 4: kill a worker mid-probe, let the lease expire, and check that the breaker is probed again rather than stuck half-open.

## 5. Files read
- Cause 1: `internal/delivery/outcome.go`, `internal/breaker/table_gen.go`, `internal/breaker/machine.yaml`, `internal/breaker/breaker.go`, `internal/worker/handle.go`, `internal/breaker/probe.go`, `docs/adr/0004-circuit-breaker.md`, `docs/adr/0006-retry-schedule.md`, `db/seed/05_history.sql`, `db/seed/receivers.yaml`, `internal/ops/rebuild_breakers.go`, `deploy/ops/0002_rebuild_breakers.yaml`.
- Cause 2: `internal/breaker/probe.go`, `internal/dispatch/publish.go`, `internal/dispatch/loops.go`, `internal/dispatch/dispatcher.go`, `deploy/services.yaml`, `db/migrations/0003_delivery_states.sql`, `docs/adr/0010-dispatcher-loops.md`.
- Cause 3: `internal/breaker/probe.go`, `internal/dispatch/claim.go`, `internal/dispatch/publish.go`, `internal/dispatch/sweep.go`, `docs/adr/0002-dispatch.md`, `docs/runbooks/endpoint-outage.md`, `db/migrations/0003_delivery_states.sql`, `db/migrations/0012_retry_to_pending.sql`.
- Cause 4: `internal/breaker/breaker.go`, `internal/breaker/probe.go`, `internal/dispatch/claim.go`, `internal/store/deliveries.go` (FinishDelivery).
- Release/gate constraints: `tools/gate/gate.go`, `tools/gate/h4.go`, `tools/gate/h5.go`, `tools/gate/conventions.go`, `tools/gate/allowlist.yaml`, `internal/ops/registry.go`, `internal/ops/backfill_attempt_counts.go`, `internal/ops/reseal_endpoint_secrets.go`, `deploy/ops/*.yaml`, `docs/adr/0009-ops-ledger-and-releases.md`, `docs/runbooks/release.md`, `db/README.md`, `db/migrations.sum`, `db/internal_tables.yaml`, `db/sealed.yaml`, `cmd/relayctl/deploy.go` (component order, grep), `cmd/relayctl/inspect.go` (breaker show), `cmd/relayctl/verify.go` (gen, grep).
- GetBreaker: `internal/api/admin.go`, `api/relay/v1/admin.proto` (Breaker parts).
- Context: `README.md`, `docs/architecture.md`, `db/migrations/0005_deliveries.sql`, `0006_breakers.sql`, `0008_dispatch_control.sql`, `0013_delivery_state_skipped.sql`, `db/seed/03_endpoints.yaml` (parts), `db/seed/singletons.sql`, `deploy/env/relay.env`, `internal/store/endpoints.go` (grep for breaker.Init), `internal/store/subscriptions.go` (grep).
