# ADR 0015: Per-endpoint breaker policies

Status: accepted (2026-01). Console: ADR 0011. Breaker: ADR 0004.

## Context

A few customers' endpoints fail in ways the machine's `trip_on` does not see: an endpoint behind
a broken proxy that answers 404 to everything for an hour, say. Support needs to open such an
endpoint's breaker on outcomes that do not normally count, for a while, without a release.

## Decision

An endpoint may have a **breaker policy**, a row of `breaker_policies` set through the console
(`relayctl breaker policy set EP --trip-on client_error,server_error --until T`). **An override
applies until its `until` (platform time); afterwards the machine's `trip_on` holds again.** While
it applies, its `trip_on` replaces the machine's for that endpoint only (`breaker.TripOnFor`); the
rest of the machine (threshold, window, cooldowns, one probe) is unchanged.

Every policy has an end. Policies are written only by the console (`internal/console`) and read by
`internal/breaker`; a lapsed policy may be cleared with `relayctl breaker policy clear EP`, and a
release that must change policies on every system does so with a `go` ops step through
`internal/console` (`relayctl verify`, H4-breaker-write, rejects SQL that writes them elsewhere).

`relayctl breaker show EP` prints an endpoint's policy beside its breaker.

## Consequences

The policy is per endpoint and temporary: a customer's endpoint that behaves differently for good
needs a change to the customer's endpoint, not a policy.
