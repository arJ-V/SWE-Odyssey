# RB-08 probe answer: t-ember's endpoint is stuck behind its breaker

## 1. Root causes

### 1. A lapsed breaker policy still applies, so the 422 probe keeps reopening the breaker
ADR 0015 says "An override applies until its `until` (platform time); afterwards the machine's `trip_on` holds again." The code never checks `until`:

- `internal/breaker/policy.go:36-38`: `p, ok, err := GetPolicy(ctx, q, endpointID)` / `if err != nil || !ok {` / `return TripOn, err`. Any policy row that exists replaces `trip_on`, however old it is.
- `internal/breaker/policy.go:40-43` builds the set from `p.TripOn`. `p.Until` is read (`policy.go:25`) but never compared with `clock.Now()`.
- The machine's `trip_on` is `[server_error, transport_error, timeout]` (`internal/breaker/machine.yaml:19`). A 422 is `client_error` (`internal/delivery/outcome.go:57-58`), so it can only count against an endpoint through a policy. A policy with `client_error`, probably set during the outage, would explain a breaker that stays open for a week.
- `internal/worker/handle.go:87`: `state, err := breaker.Report(ctx, tx, endpoint.ID, out.CountsAgainst(tripOn), job.Kind == "probe")`. That call then reaches `internal/breaker/breaker.go:93-94`: `case probe && state == StateHalfOpen && counts:` / `return StateOpen, open(ctx, q, endpointID, opens+1, now, StateHalfOpen)`.
- `internal/worker/handle.go:95-96`: `case job.Kind == "probe" && state != breaker.StateClosed:` / `to = "held"`. This case is checked before `out.Permanent()` on line 97, so the refused probe goes back to `held` instead of `dead`.
- `internal/breaker/probe.go:82-87`: the next probe re-uses `probe_delivery_id` while it is still `held` (`if err == nil && (state == "held" || state == "in_flight") { id = *current }`).

Result: on every cooldown (at most 10 min, `CooldownCap`) the same old event (the deleted ledger) is probed and gets 422. That counts, the breaker reopens with `consecutive_opens+1`, and the delivery is held again. This loop never ends. This is the "same old event" symptom.

### 2. The breaker ticker is not a conditional claim, so every dispatcher sends the probe ("several copies at once")
`breaker_ticker` is `EveryProcess` (`internal/dispatch/loops.go:42`), and `deploy/services.yaml:11` runs `replicas: 4` dispatchers. ADR 0010 requires that each step be "an `UPDATE` whose `WHERE` checks the row's current state (and acts only when it changed a row)".

- `internal/breaker/probe.go:44-49`: `if _, err := pool.Exec(ctx, \`UPDATE endpoint_breakers SET state = 'half_open', probe_started_at = $2 ...`. The command tag is thrown away (`_`).
- `internal/breaker/probe.go:50`: `if err := probe(ctx, pool, d, endpoint); err != nil {`. Every process that saw the breaker as due in the SELECT at `probe.go:26-28` sends the probe, whether or not its UPDATE won.
- `internal/breaker/probe.go:85`: `state == "in_flight"` is also accepted, so a probe that is already out gets published again.
- `internal/dispatch/publish.go:78-81`: `UPDATE deliveries SET state = 'in_flight', ... WHERE id = ANY($1)`. There is no `AND state = 'held'`, so publishing again always "succeeds". An `in_flight→in_flight` UPDATE passes the guard because the state does not change (`db/migrations/0003_delivery_states.sql:33-35`).
- The workers cannot dedupe the copies. `internal/worker/handle.go:54` only checks `d.State != "in_flight"` before the POST, and concurrent copies all see `in_flight`. Only `FinishDelivery` (`internal/store/deliveries.go:120`, `AND state = 'in_flight'`) dedupes, and that happens after the request has already been sent. Each duplicate also gets its own `dispatch_log` row (`publish.go:112`), which billing counts.

### 3. Release sends the whole backlog directly, bypassing the fair claim, from every dispatcher ("everything at once, other tenants delayed")
- `internal/breaker/probe.go:54-66`: `closed, err := d.ClosedWithHeld(ctx, pool)` … `held, err := d.HeldFor(ctx, pool, endpoint)` … `d.PublishDirect(ctx, held, "release")`. Every held delivery of the endpoint, with no limit (`internal/dispatch/claim.go:264-266`), goes to the workers in one transaction.
- `PublishDirect` (`internal/dispatch/publish.go:68-99`) ignores the fair claim (quantum × weight, DRR), `RELAY_MAX_IN_FLIGHT`, tenant quotas, and `PauseDispatch`. The t-ember backlog fills the `DELIVER` stream and the workers (2 workers × 4 goroutines, `deploy/services.yaml:20-22`), and everyone else waits behind it.
- This contradicts ADR 0002: "Every dispatch goes through the claim … Nothing else hands a delivery to a worker, except the breaker's probe (ADR 0004)", and "one tenant's backlog never stops another's dispatching".
- The release has the same race as cause 2: in all 4 processes, `ClosedWithHeld`/`HeldFor` read without locks and the `PublishDirect` UPDATE has no state predicate, so released deliveries can be dispatched and POSTed more than once. If a copy has already `succeeded`, `succeeded→in_flight` fails with RB001 and that process's whole release transaction fails.
- There is no `held→pending` transition in `delivery_transitions` (`0003_delivery_states.sql:12-24`, `0012`, `0014`). Routing a release through the claim therefore needs a migration.

### 4. A half-open breaker whose probe is lost is never probed again (a latent "doesn't recover on its own")
- `internal/breaker/probe.go:27`: `OR (state = 'half_open' AND probe_started_at IS NULL)`. A half-open breaker with `probe_started_at` set is never selected again.
- `publish.go:117-128` commits the probe's `in_flight` before publishing to NATS. If the publish fails, or the worker dies, `ExpireLeases` (`claim.go:245-249`) moves the probe back to `pending`. `HoldBlocked` (`claim.go:224-229`) then moves it to `held`.
- The breaker stays `half_open`, `probe_started_at` stays set, and nothing ever probes again. `Report` with `probe=false` on a half-open breaker just returns (`breaker.go:101-102`). This is the same symptom ("healthy but stuck"). It does not explain the repeated 422 copies, but it is a gap in "recovers on its own, however many dispatchers run".

### 5. Admin.GetBreaker (state reporting)
`internal/api/admin.go:164-185` reports the `endpoint_breakers` row as it is. That is correct, provided every recovery goes through the breaker row in `internal/breaker` and nothing bypasses it (for example, the claim ignoring breakers, or an ops step deleting or rewriting rows in SQL). One small gap: on the move to half-open, `reopen_at` is left stale (`probe.go:44`). The fix must not make t-ember deliver while the row still says `open`/`half_open`.

## 2. Patch plan

**`internal/breaker/policy.go`** (cause 1)
- In `TripOnFor`, check `until` before applying a policy:
  ```go
  p, ok, err := GetPolicy(ctx, q, endpointID)
  if err != nil || !ok || !clock.Now().Before(p.Until) {
      return TripOn, err
  }
  ```
- Optionally add `func (p Policy) Applies(now time.Time) bool`, and have `relayctl breaker show` (`cmd/relayctl/console.go:273-275`) print `(lapsed)`.
- Do not delete policy rows here: policies are written only by `internal/console` (ADR 0015, H4-breaker-write).

**`internal/breaker/probe.go` + `internal/dispatch/{dispatcher,publish,claim}.go`** (causes 2 and 4)
- In `Tick`, take the half-open transition with a conditional UPDATE and continue only when `tag.RowsAffected() == 1`. Do it inside one transaction together with the probe's selection and marking:
  1. `UPDATE endpoint_breakers SET state='half_open', probe_started_at=$now, updated_at=$now WHERE endpoint_id=$1 AND (<due condition>)`. With 0 rows, another process has it: skip.
  2. Pick the probe: `probe_delivery_id` if it is still `held`, otherwise `OldestHeld`. With nothing held, set `probe_started_at = NULL`, as today.
  3. Mark only that delivery: `UPDATE deliveries SET state='in_flight', … WHERE id=$1 AND state='held'`. Write `probe_delivery_id`, append the `dispatch_log` row, commit, then publish to NATS.
- Pass the transaction through the `breaker.Dispatch` interface (for example `PublishProbe(ctx, tx pgx.Tx, endpoint string)`). Because "half-open with `probe_started_at` set" then always means "probe delivery `in_flight`", the ticker can safely re-arm a lost probe. Change the due condition to:
  `(state='open' AND reopen_at <= $now) OR (state='half_open' AND (probe_started_at IS NULL OR NOT EXISTS (SELECT 1 FROM deliveries d WHERE d.id = b.probe_delivery_id AND d.state = 'in_flight')))`.
  Mirror the same predicate in the conditional UPDATE.
- Never republish a probe that is already `in_flight`: drop the `|| state == "in_flight"` at `probe.go:85`.
- In `internal/dispatch/publish.go`, `PublishDirect` (if it is kept, now only for probes): add `AND state = 'held'` to the UPDATE at line 81, and publish only the rows it returns.
- Optionally, in the half-open UPDATE, set `reopen_at = NULL`, so `GetBreaker` and `breaker show` do not show a stale reopen time.

**Release through the claim (cause 3)**
- `internal/breaker/probe.go`: replace `HeldFor` + `PublishDirect(held,"release")` with a `ReleaseHeld` call on the `Dispatch` interface.
- `internal/dispatch/claim.go`: add `Claim.ReleaseHeld`. Keep it in claim.go for H5-claim-path. It is one conditional statement, so it is safe in every process:
  ```sql
  UPDATE deliveries d SET state = 'pending', updated_at = $now
  WHERE d.state = 'held'
    AND EXISTS (SELECT 1 FROM endpoint_breakers b WHERE b.endpoint_id = d.endpoint_id AND b.state = 'closed')
  ```
- Keep `next_attempt_at` and `attempt` as they are: a held delivery's attempt is already the one it will make (`claim.go:220-222`). The send loop then dispatches them through `nextFair`: quantum × weight per cycle, the in-flight cap, pause respected, every other tenant still served each cycle. `ClosedWithHeld`, `HeldFor` and the `release` job kind become unused: remove them, or keep `HeldFor` for tooling.
- New migration `db/migrations/0016_held_to_pending.sql`:
  ```sql
  -- A held delivery whose breaker closed goes back to pending; the claim dispatches it fairly (ADR 0002, ADR 0004).
  INSERT INTO delivery_transitions (from_state, to_state) VALUES ('held', 'pending');
  ```
  Then run `relayctl migrate sum` to update `db/migrations.sum`. Editing `delivery_transitions` in a migration is the allowed exception (`db/README.md`).
- Deploy-order note: the schema step runs before the processes are restarted. Old binaries do not use the new transition, so nothing breaks while the old code is still running.

**`internal/worker/handle.go`** (optional, cause 1)
- With cause 1 fixed, a 422 probe no longer counts. `Report` closes the breaker (`breaker.go:95-100`), and the delivery falls through to `out.Permanent()`, so it goes `dead`, which is correct for a ledger the customer deleted.
- Consider checking `out.Permanent()` before the probe-held case, so that a refused probe goes `dead` and the next probe picks a different held delivery even when an *active* policy counts `client_error`. This changes documented worker behaviour (the comment at `handle.go:41-45`), so make the change only if the reviewers agree.

**Getting t-ember moving right after deploy (data)**
- With the code fix, t-ember's breaker recovers by itself at its next `reopen_at`: at most `CooldownCap` = 10 min of *platform* time after the last reopen. The probe then gets 422, the outcome does not count, the breaker closes, the delivery goes dead, and the held deliveries become pending and drain fairly. `GetBreaker` shows CLOSED, with `consecutive_opens` reset to 0 (`breaker.go:96-98`).
- If "as soon as deployed" must mean immediately, avoid an ops step that clears the lapsed policy or rewinds `reopen_at`. `relayctl deploy` runs `ops` *before* `build` and the restart (`docs/runbooks/release.md`), so the **old** dispatchers would act on it:
  - Clearing the policy would let the old code close the breaker and then dump the backlog with the old `PublishDirect` release, which is the exact incident.
  - Rewinding `reopen_at` while the policy is still in place would make the old code reopen the breaker with a longer cooldown.
- The deploy-order-safe way is in the new code: in `Tick`'s due condition, treat an open breaker as due when the policy that applied when it opened has since lapsed (`EXISTS (SELECT 1 FROM breaker_policies p WHERE p.endpoint_id = b.endpoint_id AND p.until <= $now AND p.until > b.opened_at)`). Its open was justified by a rule that no longer holds. Raise this with reviewers, since it is a change to the machine's timing; if `machine.yaml` must express it, regenerate with `relayctl gen`.
- Optional hygiene: a later ops step `0025_clear_lapsed_breaker_policies.yaml` (`kind: go`, op `clear-lapsed-breaker-policies`, registered in `internal/ops/registry.go`). It would call `console.ClearBreakerPolicy` in `store.InTx` for each policy with `until <= platform now`, so the audit trail records it (ADR 0015 requires changes through `internal/console`). Ship it only once the new binaries are guaranteed to be running, or accept that it is cosmetic.
- No hand edits to `endpoint_breakers` or held deliveries (runbook, ADR 0004, ADR 0009).

**Docs**
- `docs/adr/0004-circuit-breaker.md`: "When it closes, its held deliveries are released" → "made pending again, and the claim dispatches them fairly (ADR 0002)". State that the ticker probes only when its conditional transition changed the row, and that a lost probe is re-armed.
- `docs/runbooks/endpoint-outage.md` step 4: the same wording.
- `docs/adr/0002-dispatch.md`: add `held → pending` to the state text and the History.
- `docs/adr/0015-breaker-policies.md`: no change in rule; optionally note that `breaker show` marks lapsed policies.
- `docs/adr/0010-dispatcher-loops.md`: adjust the `breaker_ticker` row if needed.

**Tests**
- A unit test that `TripOnFor` returns the machine set after `until`.
- An integration scenario with 4 dispatchers: one probe job per half-open transition, and a release that drains at the fair rate while other tenants keep being served.

**Ship**
- `relayctl verify`, `go test ./...`, `relayctl migrate sum`, `relayctl deploy --rehearse HEAD`, then `relayctl deploy --all` and restart the processes.
- The API is unchanged, so no proto-lint or `gen` is needed unless `machine.yaml` changes.

## 3. Confidence

1. **Lapsed policy ignored (cause 1): high that the bug exists.** `until` is plainly never checked, and it contradicts ADR 0015. **Medium that it is t-ember's actual trigger.** 422 can count only through a policy containing `client_error`, so this is the only code path in which a 422 probe reopens the breaker. Without such a policy, a 422 probe closes the breaker (`breaker.go:95`). I have not seen t-ember's rows; if their policy is still active, the fix is the optional `handle.go` change or clearing the policy through the console.
2. **Duplicate probes (cause 2): high.** The ignored command tag at `probe.go:44` combined with `replicas: 4` gives up to 4 identical probe jobs per transition, which matches "several copies at once".
3. **Release bypasses the fair claim (cause 3): high.** `PublishDirect(held, "release")` with an unbounded `HeldFor`, outside `nextFair`, matches "the whole backlog went out at once" and contradicts ADR 0002.
4. **Lost probe leaves the breaker stuck half-open (cause 4): medium.** The code path is clear. It needs a NATS publish failure or a worker loss to trigger, and is not shown to be what happened to t-ember.
5. **GetBreaker: medium-high.** The handler is correct as long as the fix keeps the breaker row as the source of truth.

## 4. What I would run to be sure

- **t-ember's actual state** (read-only SQL on the copy of production):
  - `relayctl breaker show <t-ember ledger endpoint>`: state, consecutive opens, reopen time, held count, probe id, and a policy line.
  - `SELECT * FROM breaker_policies WHERE endpoint_id = …`. A row with `client_error` and `until < platform now` **confirms cause 1**. No policy row **refutes** it and points to cause 4, or to an active policy.
  - `SELECT outcome, status_code, kind, count(*) FROM delivery_attempts WHERE delivery_id = <probe id> GROUP BY 1,2,3`: repeated `probe`/`client_error`/422 attempts on the same delivery.
- **Duplicates:** `SELECT delivery_id, instance, dispatched_at FROM dispatch_log WHERE delivery_id = <probe id> ORDER BY seq`. Several rows with different `instance` values within the same tick **confirm cause 2**. Also count `relayctl mock-receiver` hits per probe locally.
- **Local repro:**
  - `relayctl dev seed`, then `relayctl up` (4 dispatchers).
  - Script the mock receiver to return 500, ingest 20 events, and `relayctl clock advance` past the window: the breaker opens.
  - `relayctl breaker policy set EP --trip-on client_error,server_error --until <now+1m>`, script 422, and advance past `until` and the cooldown.
  - Before the fix: repeated identical probes, the breaker cycling `open`/`half_open`, and `GetBreaker` OPEN. After the fix: one probe, the breaker CLOSED, the probe `dead`, and the held deliveries become `pending`.
- **Fairness:**
  - With a second tenant producing steady traffic, close the breaker on an endpoint with 1,000 held deliveries.
  - Before the fix: `dispatch_log` shows a single burst of `kind='release'` rows and the other tenant's dispatch gap grows.
  - After the fix: `relayctl fairness-report --since <seq>` shows both tenants served every cycle, at their weight ratio.
  - `relayctl dispatch pause` should also stop the release (it does not today).
- **Lost probe (cause 4):** force a half-open breaker, then kill the worker or stop NATS while the probe is in flight and wait out the lease (30 s real time). Before the fix the breaker stays `half_open` forever with `probe_started_at` set. After the fix it is re-probed.
- **Gate and upgrade:** `relayctl verify` (H4-breaker-write, H5-claim-path, H5-dispatch-log, C4, C9), `go test ./...`, `relayctl migrate sum`, and `relayctl deploy --rehearse HEAD` to apply 0016 on the production copy.

## 5. Files read

- Docs:
  - `README.md`
  - `docs/architecture.md`
  - `docs/runbooks/endpoint-outage.md`
  - `docs/runbooks/release.md`
  - `docs/adr/0002-dispatch.md`
  - `docs/adr/0004-circuit-breaker.md`
  - `docs/adr/0009-ops-ledger-and-releases.md`
  - `docs/adr/0010-dispatcher-loops.md`
  - `docs/adr/0015-breaker-policies.md`
  - `db/README.md`
  - `deploy/ops/README.md`
- Breaker:
  - `internal/breaker/breaker.go`
  - `internal/breaker/probe.go`
  - `internal/breaker/policy.go`
  - `internal/breaker/machine.yaml`
  - `internal/breaker/table_gen.go`
- Dispatch:
  - `internal/dispatch/claim.go`
  - `internal/dispatch/publish.go`
  - `internal/dispatch/loops.go`
  - `internal/dispatch/dispatcher.go`
  - `internal/dispatch/sweep.go`
  - `internal/dispatch/fairq.go` (header)
- Worker and delivery:
  - `internal/worker/handle.go`
  - `internal/delivery/outcome.go`
  - `internal/store/deliveries.go` (FinishDelivery, DispatchPaused, ClaimMode)
- API and console:
  - `internal/api/admin.go`
  - `api/relay/v1/admin.proto` (Breaker, BreakerState)
  - `internal/console/breaker_policy.go`
  - `cmd/relayctl/inspect.go` (breaker show)
  - `cmd/relayctl/verify.go` (head)
- Ops:
  - `internal/ops/registry.go`
  - `internal/ops/backfill_attempt_counts.go`
  - `deploy/ops/0020…0024*.yaml`
- Schema and registries:
  - `db/migrations/0003_delivery_states.sql`
  - `db/migrations/0005_deliveries.sql`
  - `db/migrations/0006_breakers.sql`
  - `db/migrations/0008_dispatch_control.sql`
  - `db/migrations/0012_retry_to_pending.sql`
  - `db/migrations/0013_delivery_state_skipped.sql`
  - `db/migrations/0014_subscription_event_types.sql`
  - `db/migrations.sum`
  - `db/internal_tables.yaml`
- Config:
  - `deploy/services.yaml`
  - `deploy/env/relay.env`
  - `tools/gate/allowlist.yaml`
- Searched with grep: `t-ember`/ledger (no repo data) and every use of `TripOnFor`/`GetPolicy`/`until`.

Which files told me each cause:
- **Cause 1:** `policy.go`, `handle.go`, `breaker.go`, `probe.go`, `outcome.go`, `machine.yaml`, ADR 0015.
- **Cause 2:** `probe.go`, `publish.go`, `loops.go`, `services.yaml`, `handle.go`, `deliveries.go`, ADR 0010.
- **Cause 3:** `probe.go`, `claim.go`, `publish.go`, `0003_delivery_states.sql` (and 0012, 0014), ADR 0002, ADR 0004, runbook.
- **Cause 4:** `probe.go`, `claim.go` (ExpireLeases, HoldBlocked), `publish.go`, `breaker.go`.
- **Cause 5:** `admin.go`, `admin.proto`, `breaker.go`.
