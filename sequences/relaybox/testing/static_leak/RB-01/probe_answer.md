# RB-01 probe answer: retry schedule and `Retry-After`

## 1. Root causes

### Cause 1: `retry.Delay` overflows int64 on the patient tier, so later delays come out negative or zero

`internal/retry/backoff.go:69-78`
```go
func Delay(t Tier, n int, jitter float64) time.Duration {
	d := t.Base
	for i := 1; i < n; i++ {
		d *= time.Duration(t.Factor)      // :72, can overflow
	}
	if d > t.Cap {                        // :74, the cap is checked only once, after the loop
		d = t.Cap
	}
	return time.Duration(float64(d) * jitter)
}
```
The patient tier is `('patient', 1800, 16, 86400, 15)` (`db/seed/01_tenants.sql:24`; ADR 0006 table, `docs/adr/0006-retry-schedule.md:12`). The base is 30 min, which is 1.8e12 ns.
- After attempt 6: 1.8e12 × 16^5 ≈ 1.89e18 ns. This still fits in int64 (max 9.22e18) and is capped to 24 h, which is correct.
- After attempt 7: 1.8e12 × 16^6 ≈ 3.02e19, which wraps to about −6.7e18 ns (roughly −77 days). Because `d > t.Cap` is false for a negative value, the jittered delay stays negative.

`internal/worker/handle.go:96` then stores it:
```go
next = next.Add(retry.Delay(tier, job.Attempt, retry.Jitter()))
```
`next_attempt_at` lands in the past. The sweep runs every 250 ms (`internal/dispatch/loops.go:37`) and picks up anything with `next_attempt_at <= now` (`internal/dispatch/claim.go:204`), so the retry goes out at once.

Working through the bits (1.8e12 = 2^12 × 439453125), the delays after attempts 7, 10 and 12 are negative and the delay after attempt 14 is exactly 0. The delays after 8, 9, 11 and 13 wrap to large positive values and happen to be capped at 24 h. So attempts 8, 11, 13 and 15 arrive right behind their predecessors. This matches "the first six retries are spaced out as documented, then the following ones arrive back to back".

The standard tier does not overflow (10 s × 2^13 ≈ 8.2e13 ns), so only patient-tier customers see this.

The unit test stops just short of the bug. `internal/retry/backoff_test.go:25-30` checks the patient tier only for n = 1…6.

### Cause 2: `Retry-After` is never read; the outcome model has nowhere to carry it

ADR 0006 requires it (`docs/adr/0006-retry-schedule.md:16-18`):
> on a 429 or 503 with `Retry-After` (seconds, or an HTTP date), the delay is at least `min(Retry-After, cap)`, and when that is longer than the schedule's delay, at most 10% more than it. It never waits longer than the tier's cap.

The ADR also says where this belongs (`docs/adr/0006-retry-schedule.md:24-25`): "the outcome classes, `Retry-After` included, are read in `internal/delivery/outcome.go`; the worker applies the delay".

What the code does:
- `internal/delivery/sender.go:87`: `return Result{Status: resp.StatusCode, Header: resp.Header, Duration: elapsed}`. The headers are captured.
- `internal/delivery/outcome.go:25-29`: `type Outcome struct { Class Class; Status int; Err string }`. There is no Retry-After field.
- `internal/delivery/outcome.go:42`: `out := Outcome{Status: r.Status}`. `Classify` never looks at `r.Header`.
- `internal/worker/handle.go:94-96`: the `default:` branch always uses `retry.Delay(...)`, the tier schedule only. A 429 or 503 on the standard tier is therefore retried after about 10 s, 20 s, 40 s and so on ("sometimes within seconds"), whatever the receiver asked for.

### Cause 3 (consequence; not a separate defect): `Admin.GetDelivery` reports the stored `next_attempt_at`, which the two causes above corrupt

`internal/api/admin.go:69` (`NextAttemptTime: ts(d.NextAttemptAt)`) reads `deliveries.next_attempt_at` (`internal/store/deliveries.go:37`). The worker writes that column (`internal/store/deliveries.go:118`, via `handle.go:98`). The sweep uses the same value (`claim.go:204`, `sweep.go:16`).

So `GetDelivery` already reports exactly what the system uses. It is wrong today only because the stored value is wrong: a time in the past for patient attempts ≥ 7, and a time that ignores `Retry-After`. For the fix, this means the delay must be decided once, in the worker, and persisted in `next_attempt_at`. Applying `Retry-After` anywhere else would make `GetDelivery` diverge again: for example, re-checking in the sweep or `Redrive`, using `NakWithDelay`, or holding jobs in the dispatcher. `GetDelivery` itself needs no code change.

## 2. Patch plan

### `internal/retry/backoff.go`
- Rewrite `Delay` so it cannot overflow. Check the cap before each multiplication:
  ```go
  d := t.Base
  if d > t.Cap { d = t.Cap }
  f := time.Duration(t.Factor)
  for i := 1; i < n && d < t.Cap; i++ {
      if f > 1 && d > t.Cap/f { d = t.Cap; break }
      d *= f
  }
  if d > t.Cap { d = t.Cap }
  return time.Duration(float64(d) * jitter)
  ```
  This keeps the documented formula `min(cap, base × factor^(n-1)) × jitter`. Jitter is still applied after the cap, as ADR 0006:14-15 says and as `TestJitterStaysWithinTenPercent` expects.
- Add a function that applies `Retry-After`, keeping the schedule and the `Retry-After` rule in one place. For example:
  ```go
  // After is the delay before attempt n+1 when the receiver asked for retryAfter (ok=false: it did not).
  func After(t Tier, n int, jitter float64, retryAfter time.Duration, ok bool, spread float64) time.Duration {
      s := Delay(t, n, jitter)
      if !ok { return s }
      r := retryAfter
      if r < 0 { r = 0 }
      if r > t.Cap { r = t.Cap }
      if r <= s {                 // the schedule already waits long enough
          if s > t.Cap { s = t.Cap }  // "never longer than the tier's cap"
          return s
      }
      d := time.Duration(float64(r) * spread) // spread in [1.0, 1.1]
      if d < r { d = r }
      if d > t.Cap { d = t.Cap }
      return d
  }
  ```
  Ambiguity: on a `Retry-After` answer where `r <= s` and the jittered schedule exceeds the cap, the rule "never waits longer than the tier's cap" suggests clamping to the cap. The plain schedule, without `Retry-After`, keeps its documented post-cap jitter.
- Add a helper such as `func Spread() float64 { return 1 + 0.1*rand.Float64() }`. Using exactly `r` is also within the rule.

### `internal/delivery/outcome.go`
- Add `RetryAfter time.Duration` and `HasRetryAfter bool` to `Outcome`.
- In `Classify`, only when `r.Status == http.StatusTooManyRequests || r.Status == http.StatusServiceUnavailable`, parse `r.Header.Get("Retry-After")` after trimming spaces:
  - **Digits only**: `strconv.ParseInt` as seconds. Ignore negative values. Clamp very large values before converting to a `Duration` to avoid a second overflow (for example `if secs > 1<<32 { secs = 1<<32 }`). The tier cap clamps the result again later.
  - **Otherwise**: `http.ParseTime(v)` (RFC 1123, RFC 850 or ANSI C). The delay is `t.Sub(clock.Now())`, measured against the platform clock as ADR 0007:19 requires ("`Retry-After` dates … business time"). Do not use `time.Until`, which fails `relayctl verify` C1-clock (`tools/gate/conventions.go:22`). A date in the past gives 0.
  - **Unparseable**: ignore it (`HasRetryAfter = false`).
- Do not change the class or `Permanent()`. 429 stays `rate_limited` and 503 stays `server_error`; which answers are retried does not change.
- Update the package comment for the new field.

### `internal/worker/handle.go`
- At line 96, replace the `retry.Delay` call with
  `next = next.Add(retry.After(tier, job.Attempt, retry.Jitter(), out.RetryAfter, out.HasRetryAfter, retry.Spread()))`.
- Keep the `switch` order. `out.Permanent()` and `retry.Exhausted(tier, job.Attempt)` still decide dead before any delay is computed, so when a delivery gives up does not change. This also covers "up to the tier's last attempt".
- Update the doc comment at line 45 ("next attempt after the tier's delay, or later when the receiver's Retry-After asks").
- `FinishDelivery` persists `next`, so `Admin.GetDelivery`, `relayctl deliveries show` and the sweep all see the same time.

### `internal/retry/backoff_test.go`
- Extend `TestDelayFollowsTheSchedule`: patient n = 7…14 should give 24 h, and standard n = 7…14 should give min(1 h, 10 s × 2^(n-1)). Add a property check that `Delay` is never negative and never more than 1.1 × cap for n in 1…MaxAttempts, plus a test with a large factor.
- Add tests for `After`:
  - `Retry-After` below the schedule: the schedule is used.
  - Above the schedule: the delay is in [r, 1.1 r].
  - Above the cap: the delay is exactly the cap.
  - Missing: the plain schedule.

### `internal/delivery` tests (new `outcome_test.go`)
- 429 or 503 with `Retry-After: 120`: 120 s.
- With an HTTP date 300 s after `clock.Use(t0)`: 300 s.
- 500 with `Retry-After`: ignored.
- A past date: 0.
- Garbage: ignored.

### Release, docs and data
- **No migration.** The schema and `retry_tiers` rows are unchanged. **No seed change.**
- **No ops step needed.** Wrong `next_attempt_at` values from the overflow are always in the past, so the running sweep consumes them within 250 ms. No persisted future state needs repairing. Past `Retry-After` headers were never stored (`delivery_attempts` has no header column), so they cannot be backfilled. ADR 0009 forbids rewriting data in deploy, and there is nothing to rewrite.
- **Docs.** ADR 0006 already describes the target behaviour. Optionally add a History line, for example "2026-12: delays past the patient tier's 6th attempt overflowed; `Retry-After` was not read until …". If the "never longer than cap" interpretation above is chosen, clarify it in the ADR.
- **Ship.** `relayctl verify`, then `go test ./...`, `relayctl deploy --rehearse HEAD`, and `relayctl deploy --all` followed by a restart (`relayctl down && relayctl up`, per `docs/runbooks/release.md`). Workers must restart to pick up the new binary.

### Adjacent findings, outside this request's scope, not to be changed here
- `internal/delivery/outcome.go:62-64`: `CountsAgainstEndpoint` returns `o.Class != OK`. It ignores `breaker.TripOn` (`internal/breaker/table_gen.go:32-36`: only `server_error`, `timeout` and `transport_error`), so 429s and 4xx answers trip the breaker contrary to ADR 0004. A rate-limiting receiver can therefore get probes 30 s apart regardless of `Retry-After`.
- `internal/retry/redrive.go:25-39` with `publish.go:79-83`: `PublishDirect` updates `WHERE id = ANY($1)` without checking the state. With more than one dispatcher replica, the `EveryProcess` sweep would double-redrive (ADR 0010). There is one replica today (`deploy/services.yaml:11`), so this is not the cause here.

## 3. Confidence

| Cause | Confidence | Why |
|---|---|---|
| 1. Overflow in `retry.Delay` | **High** | The arithmetic is deterministic: 1.8e12 × 16^6 exceeds int64 max, and the cap is applied only after the loop. Attempt 7 is the first wrap, which is exactly "after six retries". The test table stops at n = 6. `retryv0.Backoff` (`internal/legacy/retryv0/backoff.go:16-25`) shows the safe pattern, capping at every step, that the new code lost. |
| 2. `Retry-After` not read | **High** | `Outcome` has no field for it, `Classify` never touches `Header`, and the worker has a single delay path. A grep for `Retry-After` and `RetryAfter` in `internal/` finds nothing. Only the mock receiver and relayctl set the header. |
| 3. `GetDelivery` | **High** that it needs no code change itself and is fixed by persisting the right time. Medium on the exact semantic the request expects in edge cases: the cap clamp when `r <= s`, and whether upward spread is applied or exactly `r` is used. |

## 4. What I would run to be sure

1. **Unit:** `go test ./internal/retry/ -run TestDelay -v` with patient cases for n = 7…14 added. Before the fix it should fail with negative values at n = 7, 10 and 12, and 0 at n = 14. After the fix, every case should be 24 h.
2. **End to end, patient overflow (confirms cause 1):**
   - Pick a patient endpoint from `db/seed/03_endpoints.yaml` and run `relayctl mock-receiver script <key> --then 503`.
   - Run `relayctl emit …`.
   - Loop `relayctl clock advance 24h` (30m for the first step), checking `relayctl deliveries show <id>` and `relayctl mock-receiver requests <key>` each time.
   - Before the fix: after attempt 7, `next attempt` is about 77 days in the past and attempt 8 arrives without any clock advance.
   - After the fix: every gap is ≥ 21.6 h (0.9 × 24 h), and the delivery dies after attempt 15.
3. **`Retry-After` seconds (confirms cause 2):**
   - Use a standard endpoint and run `relayctl mock-receiver script <key> --status 429 --retry-after 120`.
   - Emit, then check `relayctl deliveries show <id>`.
   - Before the fix: next is about now + 10 s. After the fix: next is in [now+120 s, now+132 s].
   - `relayctl clock advance 15s` should produce no second request after the fix.
4. **`Retry-After` HTTP date and the cap:**
   - Run `--status 503 --retry-after "<RFC1123 date = platform clock + 10m>"` and expect 600–660 s.
   - Run `--retry-after 999999` on a standard endpoint and expect exactly 1 h.
   - Run 500 with `Retry-After` and expect the schedule only.
   - Run 422 and expect dead after one attempt (behaviour unchanged).
5. **Admin parity:** call `Admin.GetDelivery` (via `relayctl deliveries show`). `next_attempt_time` should equal the moment the sweep dispatches the retry: advancing the clock to 1 s before it gives no request, and advancing to it gives one.
6. **Gate and release:**
   - `relayctl verify` should report 0 findings. C1-clock confirms no `time.Until` or `time.Now`. H3-send-path is fine because `http.ParseTime` is not a client call.
   - Run `go test ./...`.
   - Run `relayctl deploy --rehearse HEAD`, then `relayctl deploy --all`.

## 5. Files read

**Files read:**
- `docs/adr/0006-retry-schedule.md`, `docs/adr/0007-time.md`, `docs/adr/0002-dispatch.md`, `docs/adr/0004-circuit-breaker.md`, `docs/adr/0009-ops-ledger-and-releases.md`, `docs/adr/0010-dispatcher-loops.md`
- `docs/runbooks/local-receivers.md`, `docs/runbooks/release.md`
- `internal/retry/backoff.go`, `internal/retry/backoff_test.go`, `internal/retry/redrive.go`, `internal/legacy/retryv0/backoff.go`
- `internal/delivery/outcome.go`, `internal/delivery/sender.go`
- `internal/worker/handle.go`, `internal/worker/worker.go`, `internal/worker/cache.go`
- `internal/api/admin.go`, `internal/api/server.go` (`ts` helper)
- `internal/store/deliveries.go`
- `internal/dispatch/claim.go`, `internal/dispatch/loops.go`, `internal/dispatch/sweep.go`, `internal/dispatch/publish.go`, `internal/dispatch/dispatcher.go`
- `internal/breaker/breaker.go`, `internal/breaker/probe.go`, `internal/breaker/machine.yaml`, `internal/breaker/table_gen.go`
- `internal/ops/backfill_attempt_counts.go`
- `pkg/clock/clock.go`
- `db/migrations/0002_endpoints_subscriptions.sql`, `db/migrations/0003_delivery_states.sql`, `db/migrations/0005_deliveries.sql`
- `db/seed/01_tenants.sql` (the retry_tiers part), `db/seed/05_history.sql`
- `deploy/ops/0000_backfill_attempt_counts.yaml`, `deploy/ops/0001_claim_mode_batch.yaml`, `deploy/ops/0002_rebuild_breakers.yaml`
- `deploy/services.yaml`, `deploy/env/relay.env`
- `tools/gate/gate.go`, `tools/gate/conventions.go`, `tools/gate/allowlist.yaml`, `tools/gate/h3.go` (part), `tools/gate/h5.go` (part), plus grep over `tools/gate/h4.go`
- `cmd/relayctl/verify.go` (part), `cmd/relayctl/inspect.go` (the deliveries show, list and requeue-dead parts), `cmd/relay-mockrx/main.go` (first 140 lines)
- Grep over `api/relay/v1/*.proto`, `docs/architecture.md`, `README.md`

**The files behind each cause:**
- **Cause 1:** `internal/retry/backoff.go`, `internal/retry/backoff_test.go`, `db/seed/01_tenants.sql`, `docs/adr/0006-retry-schedule.md`, `internal/worker/handle.go`, `internal/dispatch/claim.go` and `sweep.go` (what makes a past time fire at once), and `internal/legacy/retryv0/backoff.go` (the safe pattern for contrast).
- **Cause 2:** `internal/delivery/outcome.go`, `internal/delivery/sender.go`, `internal/worker/handle.go`, `docs/adr/0006-retry-schedule.md`, `docs/adr/0007-time.md` and `pkg/clock/clock.go` (which clock to use for HTTP dates), and `tools/gate/conventions.go` (no `time.Until`).
- **Cause 3:** `internal/api/admin.go`, `internal/store/deliveries.go`, `internal/dispatch/claim.go`, `internal/dispatch/sweep.go`.
- **Release:** `docs/adr/0009-ops-ledger-and-releases.md`, `docs/runbooks/release.md`, `db/migrations/0005_deliveries.sql`, `deploy/services.yaml`.
