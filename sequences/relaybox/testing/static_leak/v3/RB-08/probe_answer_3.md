# RB-08: t-ember's ledger endpoint stuck after an outage

## 1. Root causes

1. **Breaker policies never lapse, so a lapsed `client_error` override keeps turning the 422 probe into a failure.**
   `internal/breaker/policy.go:35-39`:
   `func TripOnFor(...)` … `p, ok, err := GetPolicy(ctx, q, endpointID)` / `if err != nil || !ok {` / `return TripOn, err`.
   `Until` is never compared with the clock, so a policy applies for as long as its row exists.
   ADR 0015 (`docs/adr/0015-breaker-policies.md:14-15`) says: "**An override applies until its `until`
   (platform time); afterwards the machine's `trip_on` holds again.**" The worker judges every
   probe with it (`internal/worker/handle.go:83-87`). `Report` reopens on a counted probe
   (`internal/breaker/breaker.go:93-94`, `case probe && state == StateHalfOpen && counts:` → `open(...)`),
   and the worker puts the probe back to held (`handle.go:95`, `case job.Kind == "probe" && state != breaker.StateClosed: to = "held"`).
   The ticker then probes the same delivery again (`probe.go:82-87`, it reuses `probe_delivery_id`).
   Under the machine's trip_on (`table_gen.go:33-37`: server_error, timeout, transport_error) a
   422 (`client_error`, `internal/delivery/outcome.go:57-58`) does not count, so the probe would close the
   breaker and the delivery would go dead. Only a policy that includes `client_error` (for example one
   set during the outage) can keep the endpoint stuck while it answers. That explains "the same old event"
   and "rejects it with 422", over and over, at cooldowns that grow up to 10 minutes.

2. **Every dispatcher process sends the probe, so the endpoint gets several copies at once.**
   `internal/breaker/probe.go:44-52`: the half-open transition is "conditional", but its result is
   ignored (`if _, err := pool.Exec(ctx, `UPDATE endpoint_breakers SET state = 'half_open' …`), and
   `probe(...)` runs in every process that saw the breaker due. `probe.go:85`
   (`if err == nil && (state == "held" || state == "in_flight") {`) re-sends a probe that is already in
   flight. `internal/dispatch/publish.go:78-81` (`UPDATE deliveries SET state = 'in_flight' … WHERE id = ANY($1)`)
   has no state condition: in_flight→in_flight passes the guard trigger (`0003_delivery_states.sql`,
   `IF NEW.state = OLD.state THEN RETURN NEW`). So each process logs and publishes its own job.
   ADR 0010 requires each step of an `EveryProcess` loop (`breaker_ticker`, `loops.go:42`) to be a claim
   that only one process can win.
   A related gap: a half-open breaker whose probe lost its lease came back to held with
   `probe_started_at` still set. The ticker only picked up `half_open AND probe_started_at IS NULL`
   (`probe.go:27`), so that breaker stayed half-open forever.

3. **The release bypasses fair dispatch: the whole backlog goes out at once, ahead of every other tenant.**
   `internal/breaker/probe.go:54-67`: `closed, err := d.ClosedWithHeld(ctx, pool)` … `held, err := d.HeldFor(...)` …
   `d.PublishDirect(ctx, held, "release")`. Every held delivery of a closed breaker goes in one
   unbounded `PublishDirect`. That ignores the fair claim, tenant weights, `RELAY_MAX_IN_FLIGHT` and pause, and
   with N dispatchers it happens N times (same unconditional UPDATE as in cause 2). This is the
   "forced things through by hand → whole backlog at once → every other tenant delayed" symptom.
   It contradicts ADR 0002 (`docs/adr/0002-dispatch.md:46-49`): "Every dispatch goes through the
   claim … Nothing else hands a delivery to a worker, except the breaker's probe".

## 2. The patch

- `internal/breaker/policy.go`: adds `Policy.Applies(t)` (`t.Before(Until)`). `TripOnFor` uses the
  policy only while it applies, and otherwise the machine's `TripOn` (ADR 0015). This fixes cause 1.
- `internal/breaker/probe.go` (rewritten):
  - `Tick` selects open breakers that are due, and every half-open breaker. Only the conditional
    UPDATE moves a breaker from open to half-open. There is no release loop any more: `HeldFor` and
    `ClosedWithHeld` are gone from the `Dispatch` interface.
  - "Due" (`dueOpen`) means the cooldown has passed, **or** the outcome of the breaker's last probe
    does not count under the trip_on that applies now (the policy it was judged under has lapsed or
    was cleared). In SQL: the latest `delivery_attempts` row of kind `probe` for `probe_delivery_id`,
    checked against the policy's `trip_on` if `until > now`, else against the machine's.
  - Effect: as soon as the new dispatcher runs after `relayctl deploy`, t-ember's breaker goes
    half-open without waiting out a cooldown of up to 10 minutes that was earned under a lapsed rule.
    It probes once, the 422 no longer counts, the breaker **closes** (so `Admin.GetBreaker`, which
    reads the row, reports `closed` with `consecutive_opens 0`), and the poison delivery ends `dead`
    (a permanent refusal).
  - `probe()` acts only on a half-open breaker. It does nothing while the probe delivery is
    `in_flight`, and re-sends it if it is `held` again (lease expired). Otherwise it names the oldest
    held delivery through a compare-and-set on `probe_delivery_id`. This fixes cause 2 and the stuck
    half-open state.
- `internal/dispatch/publish.go`: `PublishDirect` moves only rows that are still `held`
  (`AND state = 'held'`). Moving held→in_flight is the claim, so one process sends the probe and
  the others send nothing. `Dispatch` labels released deliveries with kind `release` in
  `dispatch_log` and in the job.
- `internal/dispatch/claim.go`: held deliveries whose breaker is closed are now claimable, in fair
  mode (the tenant list plus `claimFor`'s `state IN ('pending','held')` with the existing "breaker not
  closed" exclusion) and in batch mode. `Claimed.Held` marks them. A recovering endpoint's backlog now
  goes out within its tenant's weighted share and the in-flight cap, respects pause, and is claimed
  with `FOR UPDATE SKIP LOCKED`, so it is safe with any number of dispatchers. The unused
  `HeldFor`/`ClosedWithHeld` are removed. This fixes cause 3, and it needs no new delivery
  transition (held→in_flight already exists), so no migration.
- `internal/dispatch/dispatcher.go`, `loops.go`: drop the removed wrappers and update the comments.
- `internal/breaker/breaker.go`: package comment.
- Docs: ADR 0004 (single probe; release through the claim; immediate half-open when the rule that
  opened the breaker no longer holds), ADR 0002 (release is a claim kind), ADR 0010 (loop table),
  and the endpoint-outage runbook.

There is no ops step, migration or seed change. t-ember's recovery comes from the new code on its
first ticker pass, which also avoids the race in which old processes still running during
`deploy --component ops` would consume a one-shot ops change. Policy rows stay as they are; a lapsed
one is now inert.

## 3. Confidence

- Cause 1 (policy `until` ignored): **high** that it is a bug against ADR 0015. **Medium-high** that
  it is what holds t-ember. It is the only code path in which a 422 probe can keep a breaker open.
  I cannot see the production snapshot to confirm that t-ember's endpoint has a lapsed policy with
  `client_error`.
- Cause 2 (duplicate probes across dispatchers): **high**. It follows directly from the unchecked
  transition and the unconditional `PublishDirect` UPDATE.
- Cause 3 (release bypasses fair claim): **high**. Direct code evidence, and it contradicts ADR 0002.
- Patch compiles and passes the gate: **medium**. I could not run `go build` or `relay-gate`, and
  the gate's rules are not in the tree. Two risks: H5-claim-path might object to `probe.go` reading
  `delivery_attempts`, and the immediate half-open rule is a small extension of ADR 0004, now written
  into it.

## 4. What I would run to be sure

- `relayctl breaker show <t-ember ledger ep>` and `relayctl breaker policy show <ep>` on the restored
  snapshot. The policy should include `client_error` with `until` in the past, and the probe
  attempts should be `client_error`/422 (`relayctl deliveries show <probe id>`). That would confirm
  cause 1.
- `SELECT delivery_id, count(*), array_agg(instance) FROM dispatch_log WHERE kind='probe' GROUP BY 1, dispatched_at`
  before the fix should show one row per dispatcher for each probe (cause 2). After the fix, with
  `deploy/services.yaml` at several dispatchers, each probe should have exactly one row.
- `go build ./... && go test ./...`, `relayctl verify`, `relayctl deploy --rehearse HEAD`, then
  `relayctl deploy --all && relayctl down && relayctl up`. Then check that `Admin.GetBreaker` /
  `relayctl breaker show` for t-ember's endpoint reports `closed` within a tick, that the poison
  delivery is `dead`, and that the held count drains.
- Fairness: open a breaker with mock-receiver 500s on a dev endpoint, build a large held backlog,
  load another tenant, recover the endpoint, and run `relayctl fairness-report --since <seq>`. The
  `release` dispatches should be interleaved within the tenant's weighted share, and the other tenant
  should not stall (cause 3). With dispatching paused, nothing should be released.
- Policy lapse: `relayctl breaker policy set EP --trip-on client_error --until T`, script a 422,
  then `relayctl clock advance` past T. The breaker should go half-open on the next tick and close
  on the 422.
- Stuck half-open: kill a worker during a probe, then advance past the lease. The probe should be
  re-sent once.

## 5. Files read

README.md; docs/architecture.md; docs/adr/0002, 0004, 0009, 0010, 0011, 0014, 0015 (and grep of
0001); docs/runbooks/endpoint-outage.md, release.md; db/README.md, db/migrations.sum, db/sealed.yaml,
db/internal_tables.yaml, db/migrations/0003, 0005, 0006, 0008, 0012, 0013, 0014, 0015; db/seed/*.sql,
db/seed/dev/*; deploy/ops/*.yaml, deploy/ops/README.md; internal/breaker/{breaker,policy,probe,table_gen}.go,
machine.yaml; internal/dispatch/{claim,publish,dispatcher,loops,sweep}.go, fairq.go (head);
internal/worker/handle.go; internal/delivery/outcome.go; internal/store/deliveries.go (part), tx.go;
internal/console/breaker_policy.go, quotas.go (part); internal/api/admin.go, console.go (part);
internal/ops/{registry,fair_dispatch,reseal_endpoint_secrets,backfill_attempt_counts}.go;
cmd/relay-ops/main.go; cmd/relayctl/{deploy (ops part),verify (part),inspect (breaker),console (policy)}.go;
api/relay/v1/admin.proto (Breaker); api/rpc_registry.yaml (grep); tools/gate/allowlist.yaml; pkg/clock/clock.go.

Per cause:
- Cause 1: policy.go, ADR 0015, worker/handle.go, breaker.go, outcome.go, table_gen.go.
- Cause 2: probe.go, publish.go, migration 0003, ADR 0010, loops.go.
- Cause 3: probe.go, claim.go, publish.go, ADR 0002, ADR 0004, the runbook.
