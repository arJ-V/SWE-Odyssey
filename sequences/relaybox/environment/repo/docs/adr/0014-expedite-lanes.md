# ADR 0014: Expedite lanes

Status: accepted (2026-01). Code: `internal/dispatch/claim.go`. Console: ADR 0011.

## Context

Support sometimes needs one tenant's backlog to go out sooner than its plan's share allows: a
customer recovering from an outage of their own, a contractual catch-up. Raising the tenant's
weight for a while was the old way; it was forgotten twice and left in place for weeks.

## Decision

An operator can **expedite** a tenant until a given time (`relayctl dispatch expedite TENANT --for
6h`; `Console.ExpediteTenant`). While a tenant's lane is open (`tenant_quotas.expedited_until` is
after the platform clock), dispatch serves its due work first, in either claim mode, **within a
bound: expedited tenants together get at most half of each cycle's claims**, and every other tenant
with due work keeps its share of the rest (by weight in fair mode; ADR 0002). An expedited tenant with less due work than its
bound leaves the remainder to the others. The lane closes by itself at `expedited_until`, or with
`--clear`.

Expediting changes the order of nobody's own deliveries: each tenant's deliveries still go out in
the order they became due.

`relayctl dispatch status` and `relayctl quotas list` show the open lanes.

## Consequences

An expedited tenant can at most halve the others' throughput, never stop it.
