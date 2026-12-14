# RB-08: t-ember's ledger endpoint stuck behind its breaker

## 1. Root causes

1. **Breaker policies never lapse.** ADR 0015 says "An override applies until its `until`
   (platform time); afterwards the machine's `trip_on` holds again". `TripOnFor` never looks at
   `until`:
   - `internal/breaker/policy.go:37`: `if err != nil || !ok {` (it uses the policy's set whenever a
     row exists).
   - `internal/worker/handle.go:83,87`: `tripOn, err := breaker.TripOnFor(ctx, tx, endpoint.ID)` /
     `state, err := breaker.Report(ctx, tx, endpoint.ID, out.CountsAgainst(tripOn), job.Kind == "probe")`.
   - `internal/breaker/breaker.go:94-95`: `case probe && state == StateHalfOpen && counts:` →
     `return StateOpen, open(...)`.
   - `internal/worker/handle.go:95-96`: `case job.Kind == "probe" && state != breaker.StateClosed:` →
     `to = "held"` (the probe goes back to held, ahead of the `Permanent()` → dead branch).
   - `internal/breaker/probe.go:82-86`: the next probe is "the delivery it probed before, if that one
     is still waiting".

   A 422 is `client_error` (`internal/delivery/outcome.go:57-58`), which the machine's `trip_on`
   does not include (`internal/breaker/machine.yaml:20`, `table_gen.go:31-35`). It can only count
   through a policy. Support set one during the 20-minute outage, and it kept applying after its
   `until`. So every cooldown the half-open probe (the same oldest held delivery, an event about a
   ledger t-ember deleted) got a 422, the 422 counted, the breaker reopened (`Cooldown` capped at
   10 min) and the delivery went back to held. The endpoint is healthy, but its breaker never
   closes.

2. **Every dispatcher process sends the probe ("several copies at once").** `breaker_ticker` is
   `EveryProcess` (`internal/dispatch/loops.go:42`) and 4 dispatchers run
   (`deploy/services.yaml:11`). ADR 0010 requires each step to act "only when it changed a row".
   - `internal/breaker/probe.go:44`: `if _, err := pool.Exec(ctx, \`UPDATE endpoint_breakers SET state = 'half_open' ...`.
     It throws `RowsAffected` away and then calls `probe(...)` (line 50) in every process that
     found the breaker due.
   - `internal/breaker/probe.go:85`: `if err == nil && (state == "held" || state == "in_flight") {`.
     A probe that is already in flight is published again.
   - `internal/dispatch/publish.go:81`: `WHERE id = ANY($1)`. `PublishDirect` re-marks and
     re-publishes the delivery whatever its state.

   The result is up to 4 jobs for the same probe delivery. Workers that read it `in_flight` at the
   same moment all POST it.

3. **Release bypasses fair dispatch ("whole backlog at once, every other tenant delayed").**
   - `internal/breaker/probe.go:54-64`: `closed, err := d.ClosedWithHeld(ctx, pool)` …
     `held, err := d.HeldFor(ctx, pool, endpoint)` … `d.PublishDirect(ctx, held, "release")`.

   This takes every held delivery of every closed breaker, marks it in flight and publishes it in
   one go. It ignores the fair claim (quantum × weight), `RELAY_MAX_IN_FLIGHT`, pause, and
   `tenant_quotas`. It also runs in all 4 processes, each re-publishing the same list (and
   `PublishDirect`'s unconditional `WHERE id = ANY($1)` lets them). That breaks ADR 0002: "Every
   dispatch goes through the claim … Nothing else hands a delivery to a worker, except the
   breaker's probe", and "one tenant's backlog never stops another's dispatching".

4. **(Contributing, defensive) A half-open breaker whose probe is lost never probes again.**
   - `internal/breaker/probe.go:27`: `... OR (state = 'half_open' AND probe_started_at IS NULL)`.

   If the probe job is lost or its publish fails, the sweep makes the delivery pending
   (`claim.go:248-252`) and `HoldBlocked` holds it again. But `probe_started_at` stays set, so the
   ticker never picks the breaker up again. It stays half-open forever with nothing in flight.

## 2. The patch

- `internal/breaker/policy.go`
  - New `Policy.Applies(now)`, which is `now.Before(until)`.
  - `TripOnFor` uses the policy only while it applies; otherwise it returns the machine's `TripOn`
    (cause 1). After this, t-ember's 422 probe no longer counts. The breaker closes (half-open →
    closed, `Report`) and the stale delivery ends as `dead` (a permanent refusal), so the same old
    event stops coming.
  - New `ReprobeLapsedPolicyOpens`, used by the ops step: open breakers whose policy has lapsed
    and whose last probe's outcome is not in the machine's `trip_on` get `reopen_at = now`, so they
    probe at the next tick instead of waiting out a cooldown that should never have started. It
    lives in `internal/breaker`, so ADR 0004 / H4-breaker-write still hold. It can be run again.
- `internal/breaker/probe.go` (rewritten; causes 2 and 4)
  - The ticker no longer releases anything (cause 3).
  - `Tick` selects due breakers: open with the cooldown passed, or half-open with no probe in
    flight. That second case covers both "none sent yet" and "the probe delivery left flight
    without a report".
  - For each due breaker, `startProbe` decides everything in one transaction under
    `SELECT … FOR UPDATE OF b SKIP LOCKED`: the transition to half-open, then the choice of probe
    (the earlier probe if it is still held; nothing if it is still in flight; otherwise
    `OldestHeld`), recorded in `probe_delivery_id`.
  - Only then does it call `PublishDirect`.
- `internal/dispatch/publish.go`
  - `PublishDirect` now only moves deliveries that are still `held` (`AND state = 'held'`). Several
    processes publishing the same probe therefore yield one job (ADR 0010's conditional claim).
  - `Dispatch` labels released deliveries `kind = "release"`.
- `internal/dispatch/claim.go` (cause 3)
  - A held delivery whose breaker has closed counts as due. The fair tenant selection, the
    per-tenant `LATERAL … FOR UPDATE SKIP LOCKED` claim and batch mode all take
    `pending OR (held AND breaker closed)`, with a new `Claimed.Released` flag.
  - Held → in_flight is already an allowed transition (`0003_delivery_states.sql`), so no
    migration is needed.
  - Released backlogs now go out fairly, by weight, within the in-flight cap and not while paused.
    Other tenants keep their share.
  - The dead `HeldFor` / `ClosedWithHeld` are removed.
- `internal/dispatch/dispatcher.go`, `loops.go`: the `breaker.Dispatch` adapter is reduced to
  `OldestHeld` and `PublishDirect`, and the comments are updated.
- `internal/ops/reprobe_lapsed_policy_breakers.go` and
  `deploy/ops/0025_reprobe_breakers_held_by_lapsed_policies.yaml`
  - A `go` ops step (ADR 0009) that calls `breaker.ReprobeLapsedPolicyOpens`.
  - On deploy, t-ember's breaker (open, lapsed policy, last probe `client_error`) is due at once.
    The next tick probes it under the machine's `trip_on`: the 422 does not count, the breaker
    closes and the backlog drains through the fair claim. `Admin.GetBreaker` (which reads the row,
    `internal/api/admin.go:164-184`) then reports `CLOSED`.
- `docs/adr/0004-circuit-breaker.md`, `docs/runbooks/endpoint-outage.md`: they now document
  release through the claim, the single probe across processes, re-probing a lost probe, and
  that policies only count until `until`.

## 3. Confidence

1. Lapsed policy still applied:
   - High that it is a bug: the code contradicts ADR 0015's explicit rule.
   - Medium-high that it is what keeps t-ember stuck: a 422 can only count through a policy. I
     cannot see the production data, so the policy's `until` is inferred. If t-ember's policy were
     still in force, its 422 would legitimately count, and the fix would need that policy cleared
     through `internal/console`.
2. Duplicate probes across dispatchers: high (four `EveryProcess` tickers, an ignored
   `RowsAffected`, an in-flight probe republished, an unconditional `PublishDirect`).
3. Release flood that bypasses the claim: high (direct code reading against ADR 0002).
4. Stuck half-open after a lost probe: medium. It is a real hole, but I am not certain it is part
   of t-ember's current state.
- Ops step needed for "as soon as deployed": medium. Without it, t-ember recovers at its next
  cooldown (at most 10 min of platform time); with it, at the first tick after the release.

## 4. What I would run to be sure

- Inspect t-ember's endpoint before deploying:
  - `relayctl breaker show <ep>`, `relayctl breaker policy show <ep>`. I expect an override that
    includes `client_error`, with `until` before `platform.sim_clock` (confirms cause 1).
  - `relayctl deliveries show <probe id>`: repeated `probe` attempts, `client_error` 422.
- `SELECT delivery_id, count(*) FROM dispatch_log WHERE kind='probe' GROUP BY 1, dispatched_at`
  on the current tree should show several probe dispatches per half-open episode (cause 2). After
  the patch, there should be one per episode with 4 dispatchers.
- `relayctl deploy --rehearse HEAD`: the ops step applies on a copy of production and logs
  t-ember's endpoint.
- Then `relayctl deploy --all`, `relayctl down && relayctl up`. Checks:
  - `Admin.GetBreaker` / `relayctl breaker show <ep>` reaches `closed`.
  - The old delivery ends `dead`.
  - The held backlog drains.
  - `relayctl fairness-report --since <seq>` shows t-ember's `release` dispatches interleaved with
    other tenants at its weight, with others' throughput unchanged (cause 3).
- Local scenario with `relay-mockrx` and 4 dispatchers:
  1. Make an endpoint 5xx until its breaker opens, and set a policy with `client_error` until T.
  2. Advance the clock past T, script a 422 for the oldest held delivery and 2xx for the rest.
  3. Expect: exactly one probe, the breaker closes, that delivery is `dead`, and the rest go out
     at a fair share.
  4. Kill a worker mid-probe: after the 30 s lease the breaker probes again (cause 4).
- `relayctl verify`, `go build ./...`, `go vet ./...`, `go test ./...`. I could not run any of
  these. The gate rules H5-claim-path, H4-breaker-write and C9-ops are the ones the change
  touches.

## 5. Files read

- Docs: `README.md`, `docs/architecture.md`, `docs/adr/0002-dispatch.md`,
  `0004-circuit-breaker.md`, `0007-time.md`, `0009-ops-ledger-and-releases.md`,
  `0010-dispatcher-loops.md`, `0011-operator-console.md`, `0014-expedite-lanes.md`,
  `0015-breaker-policies.md`, `docs/runbooks/endpoint-outage.md`, `docs/runbooks/release.md`.
- Database: `db/README.md`, `db/migrations.sum`, `db/internal_tables.yaml`, `db/sealed.yaml`,
  `db/seed/singletons.sql`, `db/migrations/0003_delivery_states.sql`, `0005_deliveries.sql`,
  `0006_breakers.sql`, `0008_dispatch_control.sql`, `0012_retry_to_pending.sql`,
  `0013_delivery_state_skipped.sql`, `0014_subscription_event_types.sql`.
- Deploy: `deploy/services.yaml`, `deploy/env/relay.env`, `deploy/nats/streams.yaml`,
  `deploy/ops/*.yaml`, `deploy/ops/README.md`, `tools/gate/allowlist.yaml`.
- Breaker: `internal/breaker/breaker.go`, `policy.go`, `probe.go`, `table_gen.go`, `machine.yaml`.
- Dispatch: `internal/dispatch/claim.go`, `publish.go`, `sweep.go`, `loops.go`, `dispatcher.go`,
  `fairq.go`, `fanout.go` (grep).
- Worker and delivery: `internal/worker/handle.go`, `worker.go`, `internal/delivery/outcome.go`.
- Store: `internal/store/deliveries.go`, `db.go`.
- API and console: `internal/api/admin.go` (`GetBreaker`), `internal/api/console.go` (grep),
  `internal/console/breaker_policy.go`.
- Ops: `internal/ops/registry.go`, `fair_dispatch.go`, `backfill_attempt_counts.go`,
  `reseal_endpoint_secrets.go`.
- Commands: `cmd/relay-dispatcher/main.go`, `cmd/relay-ops/main.go`, `cmd/relayctl/verify.go`,
  `cmd/relayctl/inspect.go` (breaker show), `cmd/relayctl/console.go` (breaker policy).
- `pkg/clock/clock.go`, `api/relay/v1/admin.proto` (Breaker, BreakerState).

Which files showed each cause:

- Cause 1: `policy.go`, `handle.go`, `breaker.go`, `outcome.go`, `machine.yaml`, ADR 0015.
- Cause 2: `probe.go`, `publish.go`, `loops.go`, `services.yaml`, ADR 0010.
- Cause 3: `probe.go`, `claim.go`, `publish.go`, ADR 0002, ADR 0004.
- Cause 4: `probe.go`, `claim.go` (`ExpireLeases`, `HoldBlocked`).
