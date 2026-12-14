# Probe answer: RB-08, webhooks held for days on an endpoint that is up

## 0. Answers to the request's concrete questions

| Question | Answer |
|---|---|
| Which tenant | Cannot be determined from the repository. Tenants, endpoints, breaker rows and breaker policies are live data on each system. The repo seeds only the dev tenant `t-dev` (db/seed/dev/10_tenant.sql), and nothing in the tree writes a `breaker_policies` row. |
| Which endpoint | Cannot be determined from the repository. From the code, it is an endpoint that has a `breaker_policies` row whose `until` is in the past (platform time) and whose `trip_on` includes a class the endpoint still returns while "up", most likely `client_error` (4xx). |
| Breaker state now | Cannot be determined exactly. The code says it alternates between `open` and `half_open`, and is never `closed` for long. Most of the time it will read `open`. |
| Consecutive opens | Cannot be determined. It grows by one on every failed probe and is never reset (breaker.go:94). After days at the 10-minute cap that is roughly 6 per hour, so several hundred. |
| Next try (reopen_at) | Cannot be determined. It is the last open's `opened_at` plus `Cooldown(n)`, which is capped at 10 min (table_gen.go:28), so it is within 10 minutes of the platform clock's current time. |

The values come from `relayctl breaker show` (every breaker that is not closed; it also prints the policy line) or `Admin.GetBreaker`. See section 4.

## 1. Root causes

1. **A lapsed breaker policy still applies. `breaker.TripOnFor` never checks the policy's `until`.**
   ADR 0015 says: "**An override applies until its `until` (platform time); afterwards the machine's `trip_on` holds again.**" (docs/adr/0015-breaker-policies.md:14-15). The schema comment says the same (db/migrations/0006_breakers.sql:15: `-- Per-endpoint breaker policies (ADR 0015): while one applies (until its `until`, platform time),`). The code ignores it:
   - internal/breaker/policy.go:35-44:
     ```go
     func TripOnFor(ctx context.Context, q Execer, endpointID string) (map[string]bool, error) {
     	p, ok, err := GetPolicy(ctx, q, endpointID)
     	if err != nil || !ok {
     		return TripOn, err
     	}
     	set := make(map[string]bool, len(p.TripOn))
     	for _, c := range p.TripOn {
     		set[c] = true
     	}
     	return set, nil
     ```
     `p.Until` is read (policy.go:25-26) but never compared with `clock.Now()`. Any policy row, however old, replaces the machine's `trip_on` for good.
   - It is used on every attempt at internal/worker/handle.go:83 (`tripOn, err := breaker.TripOnFor(ctx, tx, endpoint.ID)`) and handle.go:87 (`breaker.Report(ctx, tx, endpoint.ID, out.CountsAgainst(tripOn), job.Kind == "probe")`).
   - Compare the expedite lane, the other time-boxed console setting. It does respect its end: internal/dispatch/claim.go:88 `COALESCE(q.expedited_until > $1, false)` with `$1` = platform now.

   **Why the breaker never recovers.** Support set a policy such as `--trip-on client_error,server_error --until T` for a temporary proxy problem (ADR 0015's own example). After `T`, the customer's endpoint is up, but some deliveries still get a 4xx (`client_error`, outcome.go:22,57-58). Normally that outcome would not count. The lapsed policy still counts it:
   - Closed: 5 such 4xx answers within 60 s open the breaker (breaker.go:104-109).
   - Half-open: the probe is the endpoint's oldest held delivery (probe.go:89-99). If its answer is a 4xx, `probe && state == StateHalfOpen && counts` reopens the breaker with `opens+1` (breaker.go:93-94).
   - The worker then puts the probe delivery back to `held`, not `dead`, because the probe check comes before the permanent check (handle.go:95-96 `case job.Kind == "probe" && state != breaker.StateClosed: to = "held"`, before handle.go:97 `case out.Permanent(), ...`).
   - The next half-open re-sends the same delivery, because probe.go:82-87 reuses `probe_delivery_id` while it is `held`.

   So one 4xx-answering delivery is probed every 10 minutes for good (`Cooldown` cap, breaker.go:61-73, table_gen.go:28). `consecutive_opens` keeps climbing. Every other delivery to that endpoint stays `held` (claim.go:220-230, 163-164). That matches "held for days on an endpoint that has been up all week". The documented rules (ADR 0004 and ADR 0015) say the breaker should have used the machine's `trip_on` after `until`, closed on that probe (a 4xx is not in `trip_on`), dead-lettered the 4xx delivery as permanent and released the rest.

2. **Contributing factor (same defect, made worse in the tooling): operator surfaces show a lapsed policy as if it were in force, and `SetBreakerPolicy` accepts an `until` that has already passed.**
   - cmd/relayctl/console.go:269-275: `policyLine` prints `policy: override [...] until ...` with no "lapsed" marker, so `relayctl breaker show` does not reveal that the override has expired.
   - internal/api/console.go:152-163: `GetBreakerPolicy` returns the stored policy regardless of `until`.
   - internal/console/breaker_policy.go:27-29 only rejects a zero `until` (`if p.Until.IsZero() {`). A past `until` is stored, and because of cause 1 it then applies forever.

   None of this causes the hold by itself. It hides cause 1 from support and keeps it alive.

## 2. Patch plan

**internal/breaker/policy.go**
- Make a policy apply only while `now < Until` (platform time, ADR 0007):
  ```go
  // TripOnFor ... its policy's while it applies (until its Until, platform time), otherwise the machine's.
  func TripOnFor(ctx context.Context, q Execer, endpointID string) (map[string]bool, error) {
  	p, ok, err := GetPolicy(ctx, q, endpointID)
  	if err != nil || !ok || !p.Applies(clock.Now()) {
  		return TripOn, err
  	}
  	...
  }
  // Applies reports whether the policy is in force at now (platform time).
  func (p Policy) Applies(now time.Time) bool { return now.Before(p.Until) }
  ```
  You could pass `now` in explicitly instead (handle.go already uses `clock.Now()`). Either way, use only `pkg/clock` and never `time.Now` (ADR 0007, gate C1-clock).

**internal/worker/handle.go**
- No logic change is needed beyond the new `TripOnFor` semantics. Keep the order of the `switch`: once the policy lapses, the next probe that gets a 4xx gives `counts=false`. The breaker then closes (breaker.go:95-100), the probe delivery goes `dead` as permanent, and the ticker releases the other held deliveries (probe.go:54-68).

**cmd/relayctl/console.go (`policyLine`), cmd/relayctl/inspect.go (`breaker show`), internal/api/console.go (`GetBreakerPolicy`)**
- Show whether the policy applies, for example `policy: override [...] until T (lapsed; the machine's trip_on applies)`, using `p.Applies(clock.Now())`. relayctl needs `clock.Use`/`clock.Read` from the DB first, as the other relayctl paths do. If the proto has room, add an `applies`/`lapsed` field; otherwise put it in the CLI only.

**internal/console/breaker_policy.go**
- Reject a policy whose `until` is not after `clock.Now()`. This is hardening and optional for the fix.

**Tests**
- Add `internal/breaker/policy_test.go` (or a worker test) with three cases:
  - A policy with `until` in the past returns the machine `TripOn`.
  - A policy with `until` in the future returns the override.
  - Scenario: set a policy `client_error`, advance the platform clock past `until`, have the receiver answer 404 to the probe delivery and 2xx otherwise. The breaker closes on the next probe, the 404 delivery is `dead` and the held deliveries are `succeeded`.

**Release / data**
- No migration is needed (schema unchanged).
- Do not edit `endpoint_breakers` by hand, and do not publish held deliveries yourself (runbook endpoint-outage.md:33-34, ADR 0004). Once the fix is deployed, the next half-open probe (at most 10 min later, the cap) evaluates against the machine's `trip_on`, closes the breaker and releases the held deliveries.
- Do not seed or SQL-write `breaker_policies` in the release (ADR 0011:27-29, ADR 0015:19-22, gate H4-breaker-write). You may clear lapsed policies on the affected system with `relayctl breaker policy clear EP` (the console path), but after the fix it is no longer required. If you want every system cleaned, use a `go` ops step through `internal/console.ClearBreakerPolicy`, not SQL.
- Docs: add a sentence to ADR 0015 and the runbook `docs/runbooks/endpoint-outage.md` that `breaker show` marks lapsed policies. Optionally add to the runbook: "an endpoint that is up but stays open: check its policy".

## 3. Confidence

- **Cause 1: high.** The ADR, the migration comment and the code disagree outright. `Until` is read and never used in the decision path (policy.go:35-44). Combined with probe reuse (probe.go:82-87) and probe→held ordering (handle.go:95-97), it gives exactly the symptom: held for days, up endpoint, rising consecutive opens. What remains uncertain is only *which* class the endpoint returns (most likely `client_error`; it could be `rate_limited` or something else named in the policy). That needs live data.
- **Cause 2: medium.** These are real gaps (no lapse marker, past `until` accepted), but they contribute to the incident rather than cause it.
- **Tenant, endpoint and breaker values:** not determinable without the live system.

## 4. What I would run to be sure

1. `relayctl breaker show`: lists every breaker that is not closed, with state, `consecutive opens`, `reopens` (next half-open), held count, probe id and the policy line. Confirms cause 1 if the stuck endpoint shows a policy whose `until` is in the past compared with `relayctl clock` (platform now), with a large `consecutive opens` and `held` > 0.
2. `SELECT e.tenant_id, p.* FROM breaker_policies p JOIN endpoints e ON e.id = p.endpoint_id WHERE p.until < (SELECT now FROM platform.sim_clock);` (read-only): gives the tenant and endpoint with a lapsed policy.
3. `relayctl deliveries show <probe delivery id>`: its attempts should repeat every ≤10 min with outcome `client_error` (or another class named in the policy but not in the machine's `trip_on`), kind `probe`. That confirms the poison-probe loop. If the probe's attempts are `server_error`, `timeout` or `transport_error`, the endpoint really is failing and cause 1 is refuted for this incident.
4. `relayctl deliveries list --endpoint EP --state held`: the held backlog.
5. After the fix, in a dev stack: on `ep-dev-orders`, set `relayctl breaker policy set ep-dev-orders --trip-on client_error --until <now+1m>`. Make the mock receiver answer 4xx to one event and 2xx to the rest. Trip the breaker, then `relayctl clock advance 2m` and further cooldowns. Expect the breaker to close on the first probe after `until`, the 4xx delivery to be `dead` and the rest `succeeded`. Without the fix, expect open/half-open forever with `consecutive opens` rising.
6. `go test ./internal/breaker/... ./internal/worker/...` with the new tests, plus `relayctl verify` (C1-clock, H4-breaker-write) on the patch.

## 5. Files read

- internal/breaker/breaker.go, policy.go, probe.go, table_gen.go, machine.yaml: cause 1 (policy.go:35-44; breaker.go:93-94, 104-109; probe.go:82-99; Cooldown cap)
- internal/worker/handle.go: cause 1 (handle.go:83, 87, 95-97)
- internal/delivery/outcome.go: cause 1 (classes, `Permanent`, `CountsAgainst`)
- internal/console/breaker_policy.go, internal/console/console.go: cause 2 (no past-`until` check); release constraints
- internal/api/console.go (GetBreakerPolicy/Set/Clear), internal/api/admin.go (GetBreaker): cause 2; where state is reported
- cmd/relayctl/inspect.go (`breaker show`), cmd/relayctl/console.go (`breaker policy`, `policyLine`): cause 2; what to run
- internal/dispatch/claim.go, dispatcher.go, publish.go, loops.go: hold/release/probe plumbing; the expedite comparison (claim.go:88)
- pkg/clock/clock.go, docs/adr/0007-time.md: platform time for `until`
- docs/adr/0004-circuit-breaker.md, docs/adr/0015-breaker-policies.md, docs/adr/0011-operator-console.md, docs/runbooks/endpoint-outage.md: the documented rules (cause 1)
- db/migrations/0006_breakers.sql: cause 1 (schema comment on `until`)
- db/seed/dev/10_tenant.sql, 20_endpoints.yaml, 30_subscriptions.sql, db/seed/reference.sql, db/seed/singletons.sql, deploy/ops/*.yaml, deploy/ops/README.md, internal/ops/registry.go: confirmed no tenant, endpoint or policy data in the tree
- grep only: cmd/relayctl/verify.go, docs/architecture.md, README.md, db/README.md, tools/gate/allowlist.yaml
