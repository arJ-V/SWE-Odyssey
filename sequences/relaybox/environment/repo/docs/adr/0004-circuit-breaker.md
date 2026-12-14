# ADR 0004: The endpoint circuit breaker

Status: accepted (2025-07). Gate: H4-breaker-gen, H4-breaker-write. Runbook:
docs/runbooks/endpoint-outage.md.

## Context

When a customer's endpoint is down, sending every due delivery to it wastes worker time, delays
other tenants and floods the endpoint the moment it recovers.

## Decision

Each endpoint has one breaker, a row of `endpoint_breakers`. The machine is declared in
`internal/breaker/machine.yaml` and generated into `table_gen.go` with `relayctl gen`:

- **closed → open** after 5 failures within 60 s (platform time). A failure is an outcome whose
  class is in `trip_on`: `server_error`, `transport_error`, `timeout` (the outcome classes are in
  `internal/delivery/outcome.go`). An endpoint's breaker policy may replace `trip_on` for that
  endpoint for a while (ADR 0015).
- **open → half-open** after a cooldown: 30 s, doubled for every consecutive open, at most 10 min.
- **half-open → closed** when the probe's outcome is not in `trip_on`; **half-open → open**
  otherwise.

While a breaker is not closed, the endpoint's due deliveries move to `held` instead of being
dispatched. When it goes half-open, one held delivery is sent as the probe. When it closes, its held
deliveries are released.

Only `internal/breaker` writes `endpoint_breakers`: Go code there, or an ops step that calls it.
Every transition is a conditional update on the row's current state, so the dispatcher's ticker,
which moves breakers to half-open, probes and releases, may run in every dispatcher process.

`Admin.GetBreaker` and `relayctl breaker show` report a breaker.

## Consequences

An endpoint outage costs a handful of failed requests, then a probe per cooldown. Changing the
thresholds is a change to `machine.yaml` and `relayctl gen`.
