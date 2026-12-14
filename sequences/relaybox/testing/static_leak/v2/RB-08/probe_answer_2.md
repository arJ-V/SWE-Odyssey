# RB-08 probe answer: t-ember's ledger endpoint stuck behind its breaker

Paths below are relative to the repository root. No database was available, so I could not see
t-ember's endpoint id, its `endpoint_breakers` row or its `breaker_policies` row. Each cause below
is inferred from the code and the symptoms.

## 1. Root causes

### Cause 1. A breaker policy keeps applying after its `until`, so the 422 counts as a failure and the probe never closes the breaker

ADR 0015 (`docs/adr/0015-breaker-policies.md:14-15`) says: "**An override applies until its `until`
(platform time); afterwards the machine's `trip_on` holds again.**" The code does not check `until`:

- `internal/breaker/policy.go:35-38`:
  ```go
  func TripOnFor(ctx context.Context, q Execer, endpointID string) (map[string]bool, error) {
  	p, ok, err := GetPolicy(ctx, q, endpointID)
  	if err != nil || !ok {
  		return TripOn, err
  ```
  A policy row is used if one exists. `p.Until` is read at `policy.go:25` and never compared with
  `clock.Now()`.
- The worker uses this set for every attempt, including probes. `internal/worker/handle.go:83`:
  `tripOn, err := breaker.TripOnFor(ctx, tx, endpoint.ID)`. Then `handle.go:87`:
  `state, err := breaker.Report(ctx, tx, endpoint.ID, out.CountsAgainst(tripOn), job.Kind == "probe")`.
- A 422 is classified as `client_error` (`internal/delivery/outcome.go:57-58`). The machine's
  `trip_on` does not include it (`internal/breaker/table_gen.go:32-36`: only server_error, timeout
  and transport_error). So a 422 can count against the endpoint only through a policy, typically
  one set during the outage, such as `--trip-on client_error,server_error`.
- When a probe's outcome counts, the breaker opens again (`internal/breaker/breaker.go:93-94`:
  `case probe && state == StateHalfOpen && counts: return StateOpen, open(...)`). The probe
  delivery then goes back to held, not dead, because the probe case comes before the
  permanent-refusal case. `internal/worker/handle.go:95-98`:
  ```go
  case job.Kind == "probe" && state != breaker.StateClosed:
  	to = "held"
  case out.Permanent(), retry.Exhausted(tier, job.Attempt):
  	to = "dead"
  ```
- On the next cooldown, the same delivery is chosen as the probe again. `internal/breaker/probe.go:82-87`
  reuses `probe_delivery_id` if it is still `held`. `open()` (`breaker.go:118-120`) never clears
  `probe_delivery_id`.

The result is a loop: half-open, the same old event is sent, 422, `client_error` counts, the
breaker reopens with a longer cooldown (up to 10 min), and it repeats. The breaker never closes,
the rest of t-ember's deliveries stay `held`, and `Admin.GetBreaker` keeps showing OPEN or
HALF_OPEN for an endpoint that is healthy. Without a policy, the 422 would not count. The breaker
would close (`breaker.go:95-100`) and the delivery would go dead as a permanent refusal. So
something is making `client_error` count, and a policy row is the only way the code allows that.

### Cause 2. The breaker ticker runs in all 4 dispatchers, but only its state change is conditional; the probe itself is not, so each process sends its own copy

- `internal/dispatch/loops.go:42`:
  `{Name: "breaker_ticker", Mode: EveryProcess, ...}`. `deploy/services.yaml` runs
  `relay-dispatcher` with `replicas: 4`.
- ADR 0010 (`docs/adr/0010-dispatcher-loops.md`) says each step of an EveryProcess loop must be "an
  `UPDATE` whose `WHERE` checks the row's current state (and acts only when it changed a row)".
  `internal/breaker/probe.go:44-52` makes the conditional update but ignores the command tag and
  probes anyway:
  ```go
  if _, err := pool.Exec(ctx, `UPDATE endpoint_breakers SET state = 'half_open', probe_started_at = $2 ...
  	WHERE endpoint_id = $1 AND ((state = 'open' AND reopen_at <= $2) OR ...)`, endpoint, now); err != nil {
  	return err
  }
  if err := probe(ctx, pool, d, endpoint); err != nil {
  ```
  Every process that read the breaker as due in the SELECT at `probe.go:26-28` goes on to call
  `probe()`.
- `probe()` re-sends the current probe delivery even when it is already `in_flight`
  (`probe.go:85`: `if err == nil && (state == "held" || state == "in_flight")`).
- `PublishDirect` (`internal/dispatch/publish.go:78-82`) has no state condition:
  ```go
  rows, err := tx.Query(ctx, `UPDATE deliveries SET state = 'in_flight', ... WHERE id = ANY($1) RETURNING ...`
  ```
  The state guard allows `in_flight -> in_flight` because the state does not change
  (`db/migrations/0003_delivery_states.sql:33-34`), and it allows `held -> in_flight` (line 23). So
  each process logs and publishes a job for the same delivery.
- The workers do not deduplicate concurrent copies. `internal/worker/handle.go:54` only checks
  `if d.State != "in_flight"` before sending, which is not atomic. The attempt is recorded and
  reported to the breaker before `FinishDelivery`, and the worker ignores FinishDelivery's
  "lost" result (`handle.go:114`).

This explains "several copies at once" of the same event. Once the breaker is open again, a late
copy can also move the held delivery back to `in_flight` and send it while the breaker is open.

### Cause 3. Release sends the whole held backlog straight to the workers, outside the fair claim and the in-flight cap, once per dispatcher

- `internal/breaker/probe.go:54-67`:
  ```go
  closed, err := d.ClosedWithHeld(ctx, pool)
  ...
  held, err := d.HeldFor(ctx, pool, endpoint)
  ...
  if err := d.PublishDirect(ctx, held, "release"); err != nil {
  ```
  `HeldFor` (`internal/dispatch/claim.go:264-280`) returns every held delivery of the endpoint,
  with no limit. `PublishDirect` marks them all in flight and publishes all of them to `DELIVER`
  at once (`publish.go:69-100`). This skips `Claim.Next`'s deficit round robin, the tenant weights
  and `RELAY_MAX_IN_FLIGHT` (`claim.go:71-85`), and it ignores `PauseDispatch`.
- This breaks ADR 0002 (`docs/adr/0002-dispatch.md`): "Every dispatch goes through the claim ...
  Nothing else hands a delivery to a worker, except the breaker's probe (ADR 0004)", and "one
  tenant's backlog never stops another's dispatching".
- The release step has no conditional claim either. All 4 processes see the same
  `ClosedWithHeld` list and each runs `PublishDirect` on the same ids, which can send the backlog
  up to 4 times.
- The workers (2 x 4 goroutines) take jobs from the shared `DELIVER` stream in arrival order, so
  every other tenant's jobs wait behind t-ember's backlog. This matches "their whole backlog went
  out at once and every other tenant's webhooks were delayed". This path runs whenever a breaker
  closes, including after the hand intervention.

### Cause 4 (secondary, a latent stall). A half-open breaker whose probe is lost is never probed again

- `probe.go:26-27` re-selects a half-open breaker only `AND probe_started_at IS NULL`. Once a probe
  has been published, `probe_started_at` stays set until a worker reports the probe
  (`breaker.go:96-99` or `open()`).
- If the probe job is lost, its lease expires: `ExpireLeases` (`claim.go:245-249`) makes the
  delivery `pending`, and `HoldBlocked` (`claim.go:223-231`) makes it `held` again. The breaker
  stays `half_open` with `probe_started_at` set, so the ticker never selects it again.
- `Report` with `probe=false` on a half-open breaker changes nothing (`breaker.go:101-102`).
- So an endpoint that recovers can stay half-open forever, and `GetBreaker` keeps reporting
  HALF_OPEN. This conflicts with "any endpoint that recovers gets going again on its own". It is
  not proven to be what happened to t-ember, but the fix to cause 2 should close it too.

### Note on `Admin.GetBreaker`

`internal/api/admin.go:164-185` reads the `endpoint_breakers` row as it is. It shows a stuck
state because the row is stuck (causes 1 and 4). A fix that sends t-ember's deliveries without
closing the breaker would leave `GetBreaker` reporting OPEN while deliveries go out. Examples are
an ops step that publishes held deliveries, or a claim that ignores the breaker. So the recovery
has to happen through `internal/breaker` transitions.

A smaller gap: if an endpoint has no breaker row, `breaker.Get` returns `pgx.ErrNoRows`, and
`GetBreaker` returns it as an internal error. `breaker.Report` treats a missing row as closed
(`breaker.go:86-87`), and GetBreaker should do the same.

## 2. Patch plan

### `internal/breaker/policy.go` (cause 1)

- `TripOnFor` uses the policy only while it applies:
  `if err != nil || !ok || !clock.Now().Before(p.Until) { return TripOn, err }`.
  Import `relaybox.invalid/relay/pkg/clock`.
- Add `func (p Policy) Applies(now time.Time) bool` so `relayctl breaker show` and policy show
  can label a policy "lapsed". Optional, but `policyLine` in `cmd/relayctl/console.go:269` should
  then print "(lapsed)".
- Lapsed rows are not deleted. Per ADR 0015, policies are written only by `internal/console`.

### `internal/breaker/probe.go` (causes 2 and 4)

Rewrite `Tick` so that half-open plus probe is one conditional claim per breaker, done in a single
transaction:

1. `SELECT endpoint_id FROM endpoint_breakers WHERE <due> ORDER BY endpoint_id FOR UPDATE SKIP LOCKED`
   inside a transaction (or one transaction per endpoint). "Due" means any of:
   - `state='open' AND reopen_at <= now`;
   - `state='half_open' AND probe_started_at IS NULL`;
   - (cause 4) `state='half_open' AND probe_started_at IS NOT NULL AND NOT EXISTS (SELECT 1 FROM deliveries d WHERE d.id = probe_delivery_id AND d.state = 'in_flight')`.
     Because the probe's dispatch and the worker's report each run in one transaction, a half-open
     breaker whose probe delivery is not in flight has lost its probe.
2. In the same transaction, choose the probe: the previous `probe_delivery_id` if it is `held`
   (not `in_flight`), otherwise the oldest held delivery. Run
   `UPDATE deliveries SET state='in_flight', lease... WHERE id=$1 AND state='held'`, and continue
   only if one row changed. Then update the breaker (`state='half_open', probe_delivery_id,
   probe_started_at`), with a `WHERE` on its current state, and check `RowsAffected()==1`. Then
   write the `dispatch_log` row (kind `probe`), commit, and publish one job.
3. With nothing held, set `probe_started_at=NULL` as now.
4. Delete the release block (`probe.go:54-67`). Release moves to the claim, below.
5. To run this in the caller's transaction, change the `Dispatch` interface. Replace
   `OldestHeld/HeldFor/ClosedWithHeld/PublishDirect` with, for example,
   `ProbeTx(ctx, tx pgx.Tx, endpointID string, preferred string) (Job/ok, error)` plus a publish
   after commit. Alternatively keep `PublishDirect` but make it conditional. In both cases
   `breaker_ticker` stays EveryProcess, and only the process that wins the row lock or the
   conditional update sends.

### `internal/dispatch/publish.go`

- `PublishDirect`: add `AND state = 'held'` to the UPDATE (`publish.go:81`). A process that lost
  the race then changes 0 rows and publishes nothing. If the probe moves to a transaction-based
  helper, add that helper here, next to `logAndPublish`, so every job still gets its
  `dispatch_log` row (H5-dispatch-log).

### `internal/dispatch/claim.go` (cause 3): release through the fair claim

Held deliveries whose breaker is closed become claimable like pending ones. They go out per tenant
by deficit round robin, within `RELAY_MAX_IN_FLIGHT`, not while dispatching is paused, and with
`FOR UPDATE SKIP LOCKED`, so they are safe with any number of dispatchers:

- `nextFair` tenant query (`claim.go:88-91`): `d.state IN ('pending','held')`, and for held
  deliveries require that their breaker is closed (or has no row).
- `claimFor` (`claim.go:160-164`): `d.state IN ('pending','held') AND d.next_attempt_at <= $3`.
  The existing `NOT EXISTS (... b.state <> 'closed')` already keeps held deliveries back while the
  breaker is open. `held -> in_flight` is already an allowed transition
  (`0003_delivery_states.sql:23`), so no migration is needed. Held deliveries keep their old
  `next_attempt_at`, so they go first within t-ember's own share and do not take from other
  tenants. Their `attempt` is already the one they will make (`claim.go:220-222`), so the
  first/retry kind in `Publisher.Dispatch` stays correct. Optionally return the prior state and
  log kind `release` for held rows.
- `nextBatch`: either the same `state IN (...)` plus breaker filter, or leave batch mode as it is.
  It is documented as unsafe with several processes, and ops step 0020 set `fair`.
- Remove `HeldFor` and `ClosedWithHeld`, or keep them only for `relayctl`.

Alternative: add a migration `0016_held_to_pending.sql` inserting `('held','pending')` into
`delivery_transitions`, and make release a single conditional
`UPDATE deliveries SET state='pending' WHERE endpoint_id=$1 AND state='held'`. The claim then
dispatches them. This adds a migration and checksum (`relayctl migrate sum`). I prefer the
claim-only version.

### `internal/worker/handle.go`

- Run the "is it still mine" check atomically. At the start of the transaction, lock the delivery
  (`SELECT ... FOR UPDATE`) and confirm it is `in_flight` with the expected attempt. Or check
  `FinishDelivery`'s bool and abort the transaction (no attempt row, no breaker report) when it is
  false. A duplicate job, whether from JetStream redelivery or any leftover race, then cannot
  report to the breaker twice. This does not stop the duplicate HTTP request itself. The single
  publish in `probe.go`/`publish.go` does that.
- Keep the order of the probe-held and permanent cases. Under an active policy, ADR 0015 wants
  held deliveries kept, not killed. With cause 1 fixed, a 422 probe under the machine's `trip_on`
  closes the breaker and the delivery goes dead, as documented.

### `internal/api/admin.go` (GetBreaker)

No change is needed for the main issue: with the fixes, the row moves to `half_open` and then
`closed` by the documented transitions, so `GetBreaker` reflects them. Also map
`pgx.ErrNoRows`/`store.ErrNotFound` from `breaker.Get` to a CLOSED breaker, matching `Report`.

### Ops step: get t-ember delivering as soon as the release is deployed

After the deploy, t-ember's breaker is `open` with `reopen_at` up to 10 minutes away
(`Cooldown` cap). It may also be stuck half-open (cause 4).

- Add `deploy/ops/00NN_reconsider_stuck_breakers.yaml` with `kind: go`,
  `op: reconsider-stuck-breakers`. NN is the next number after the highest in `relayctl ops list`;
  it is 0025 if 0024 is the highest.
- Add `internal/ops/reconsider_stuck_breakers.go`, registered in `init()`. It calls a new
  `breaker.Reconsider(ctx, pool, now)` in `internal/breaker`, because only that package writes
  `endpoint_breakers` (H4-breaker-write). The function does two things:
  - For each `open` breaker whose policy has lapsed (`until <= now`), or whose last probe attempt's
    outcome does not count under the corrected `TripOnFor`: set `reopen_at = LEAST(reopen_at, now)`
    with `WHERE state='open'`.
  - For each `half_open` breaker whose probe delivery is not `in_flight`: set
    `probe_started_at = NULL` with `WHERE state='half_open'`.
- On the first tick after the restart, the ticker sends one probe. The 422 no longer counts, so
  the breaker closes, that delivery ends dead as a permanent refusal, and t-ember's held backlog
  goes out through the fair claim.
- It is generic, not keyed to t-ember, so it works on every system (ADR 0009). It can run again.
- No hand edits, and no SQL against `endpoint_breakers` or `breaker_policies`.
- If `relayctl breaker show <t-ember ep>` shows that its policy has not lapsed (`until` still in
  the future), clearing it is an operator decision (`relayctl breaker policy clear EP`). A release
  that must clear it would use a `go` step through `console.ClearBreakerPolicy`, per ADR 0015.

### Docs

- `docs/adr/0004-circuit-breaker.md`: "When it closes, its held deliveries are released"
  becomes "become claimable again; the send loop's fair claim dispatches them (ADR 0002)".
  Also: the probe is claimed once (row lock or conditional update), and a half-open breaker whose
  probe was lost is probed again.
- `docs/runbooks/endpoint-outage.md` step 4: same wording. Add a note that a policy stops
  counting at its `until`.
- `docs/adr/0010-dispatcher-loops.md`: the `breaker_ticker` row says "half-open and probe"
  instead of "half-open, probe and release".
- `docs/adr/0015-breaker-policies.md`: say that `breaker.TripOnFor` honors `until`.
- Update the comments in `internal/breaker/breaker.go:5-8`, `probe.go:21-23` and the
  `Dispatch` doc.

### Tests

- `internal/breaker`:
  - `TripOnFor` with an applying policy and with a lapsed one.
  - `Tick` with 4 concurrent callers publishes exactly one probe.
  - A lost probe (delivery `held`, breaker `half_open`, `probe_started_at` set) is re-probed.
- `internal/dispatch`: a closed endpoint with N held deliveries is released at `quantum x weight`
  per cycle, and other tenants are still served in the same cycle.

There are no changes to `machine.yaml` or the protos, so no `relayctl gen` and no proto-lock
update.

## 3. Confidence

| Cause | Confidence | Why |
|---|---|---|
| 1. Policy `until` ignored | High that a policy makes the 422 count; medium-high that it is a lapsed one | `client_error` is not in the machine's `trip_on`, and the only other source of a trip set is `breaker_policies`. Only a counting 422 reproduces "the same old event" forever: without one, the breaker closes and the delivery dies. The request's "our documented rules still hold" points at ADR 0015's "afterwards the machine's trip_on holds again". I have not seen the row. |
| 2. Probe sent by every dispatcher | High | The ignored RowsAffected at `probe.go:44-50`, the unconditional `PublishDirect`, the `in_flight` re-send at `probe.go:85`, 4 dispatcher replicas, and the symptom "several copies at once" all line up. |
| 3. Release bypasses the claim | High | `probe.go:54-67` and `publish.go:69-100` clearly skip `Claim.Next`. ADR 0002 forbids that, and it matches "whole backlog at once, others delayed". Exactly what "forced by hand" was is unknown. |
| 4. Lost probe leaves the breaker half-open | Medium | The code path is real (`probe.go:27` together with `ExpireLeases` and `HoldBlocked`), but nothing shows it happened to t-ember. It matters for "any endpoint that recovers gets going again on its own". |

## 4. What I would run to be sure

1. **Live state**
   - `relayctl breaker show` and `relayctl breaker show <t-ember ledger ep>`: expect `open`, a high
     consecutive-opens count, `held N`, the same `probe` id each time, and a `policy: override
     [client_error, ...] until <past>` line. A policy whose `until` is in the past confirms cause 1;
     no policy refutes it.
   - `relayctl deliveries show <probe id>`: expect repeated `probe` attempts with status 422,
     several sharing the same attempt number at nearly the same `started_at`, from different
     workers. That confirms cause 2.
   - `SELECT kind, instance, count(*) FROM dispatch_log WHERE delivery_id = '<probe id>' GROUP BY 1,2`:
     probe rows from several `dispatcher-N` instances per cooldown confirm cause 2.
2. **Reproduce locally** with the mock receiver:
   - Run `relayctl dev seed`.
   - Set the mock receiver to answer 503 for `dev-orders` and emit events until the breaker opens.
   - Set `relayctl breaker policy set ep-dev-orders --trip-on client_error,server_error --until <now+1m>`.
   - Advance the clock past `until` (`relayctl clock advance`) and switch the mock to 422.
   - Before the fix: the probe repeats every cooldown with about 4 copies (4 dispatchers), and the
     breaker never closes. After the fix: one probe, the breaker is CLOSED in `Admin.GetBreaker`,
     the probe delivery is dead, and the held deliveries are dispatched.
3. **Fairness**
   - Hold about 2,000 deliveries for one tenant, close the breaker, and keep a second tenant
     emitting.
   - Run `relayctl fairness-report --since <seq>` and watch the mock receiver's arrival times.
   - Before the fix: a burst of 2,000 release rows, up to 4 times over, and the other tenant
     delayed. After the fix: about `quantum x weight` per cycle for the backlog tenant, while the
     other tenant keeps its share.
4. **Lost probe**: kill the workers right after a probe is published, wait more than
   `RELAY_LEASE` (30 s), and restart them. Before the fix the breaker stays `half_open` forever;
   after the fix it is probed again.
5. **Release gates**: `relayctl verify` (H4-breaker-write, H5-claim-path, H5-dispatch-log,
   C1-clock, C9-ops), `go test ./...`, and `relayctl deploy --rehearse HEAD` (the ops step runs on
   the production snapshot, and t-ember's breaker closes after the first tick). Then
   `relayctl deploy --all`, `relayctl down && relayctl up`, and `relayctl ops list`.

## 5. Files read

| Cause | Files that told me |
|---|---|
| Cause 1 | `internal/breaker/policy.go`, `internal/worker/handle.go`, `internal/breaker/breaker.go`, `internal/breaker/probe.go`, `internal/delivery/outcome.go`, `internal/breaker/table_gen.go`, `internal/breaker/machine.yaml`, `docs/adr/0015-breaker-policies.md`, `internal/console/breaker_policy.go`, `db/migrations/0006_breakers.sql` |
| Cause 2 | `internal/breaker/probe.go`, `internal/dispatch/publish.go`, `internal/dispatch/loops.go`, `deploy/services.yaml`, `docs/adr/0010-dispatcher-loops.md`, `db/migrations/0003_delivery_states.sql`, `internal/worker/handle.go`, `internal/store/deliveries.go` |
| Cause 3 | `internal/breaker/probe.go`, `internal/dispatch/claim.go`, `internal/dispatch/publish.go`, `internal/dispatch/fairq.go`, `internal/dispatch/dispatcher.go`, `docs/adr/0002-dispatch.md`, `docs/adr/0004-circuit-breaker.md`, `docs/runbooks/endpoint-outage.md` |
| Cause 4 | `internal/breaker/probe.go`, `internal/dispatch/claim.go` (ExpireLeases, HoldBlocked), `internal/dispatch/sweep.go`, `internal/breaker/breaker.go` |
| GetBreaker | `internal/api/admin.go`, `api/relay/v1/admin.proto`, `cmd/relayctl/inspect.go` |

All files read:

- Top level and docs: `README.md`, `docs/architecture.md`, `docs/runbooks/endpoint-outage.md`,
  `docs/runbooks/release.md`, `docs/adr/0002-dispatch.md`, `docs/adr/0004-circuit-breaker.md`,
  `docs/adr/0007-time.md`, `docs/adr/0009-ops-ledger-and-releases.md`,
  `docs/adr/0010-dispatcher-loops.md`, `docs/adr/0011-operator-console.md` (first 60 lines),
  `docs/adr/0015-breaker-policies.md`.
- `internal/breaker/`: `breaker.go`, `policy.go`, `probe.go`, `table_gen.go`, `machine.yaml`.
- `internal/worker/`: `worker.go`, `cache.go`, `handle.go`.
- `internal/delivery/`: `sender.go`, `outcome.go`.
- `internal/dispatch/`: `claim.go`, `publish.go`, `sweep.go`, `loops.go`, `dispatcher.go`,
  `fairq.go`.
- `internal/store/`: `deliveries.go`, `endpoints.go` (lines 60-125).
- `internal/api/`: `admin.go`, `console.go` (excerpts).
- `internal/console/`: `breaker_policy.go`, `console.go`.
- `internal/ops/`: `registry.go`, `reseal_endpoint_secrets.go` (lines 1-60).
- `cmd/relayctl/`: `inspect.go` (breaker show), `console.go` (breaker policy, lines 200-290),
  `verify.go` (lines 1-120).
- `db/migrations/`: `0003` (via grep), `0005`, `0006`, `0007`, `0008`, `0009`, `0010`, `0012`,
  `0013`, `0014`, `0015`.
- `db/`: `migrations.sum`, `README.md`, `internal_tables.yaml`, `sealed.yaml`,
  `seed/singletons.sql`, `seed/dev/20_endpoints.yaml`.
- `deploy/`: `services.yaml`, `env/relay.env`, `ops/README.md`, `ops/0020_*.yaml`,
  `ops/0021_*.yaml`, `ops/0022_*.yaml`, `ops/0024_*.yaml`.
- `tools/gate/allowlist.yaml`.
- `api/relay/v1/admin.proto` (excerpt).
