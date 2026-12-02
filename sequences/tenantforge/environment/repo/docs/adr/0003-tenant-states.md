# ADR 0003: tenant states

Status: accepted

## Decision

A tenant is in exactly one state: `provisioning`, `active`, `suspended`, `offboarding` or `deleted`.
The legal moves are the `TRANSITIONS` table in `tenancy/state.py`.

- The only way to change a tenant's state is `tenancy.state.transition()`. It is conditional on the
  tenant's `version`: if the tenant changed since the caller read it, the move fails with
  `VersionConflict` and nothing happens. A move that is not in the table fails with
  `IllegalTransition`.
- Every move publishes `TenantStateChanged` on `tf-bus`. The contract is
  `contracts/events/TenantStateChanged.json`; `common/events.py` refuses a detail that does not
  match its contract, and an event type without a contract cannot be published.
- An operation that finds the tenant already in the state it wants has nothing to do: it must not
  call `transition()` again, and so publishes nothing.

`tfctl verify` checks that nothing else writes the state, that events are published only through
`common/events.py`, and that the contract's state list matches `STATES`.

## Why

Billing and support both consume the event stream. A state changed behind its back, or announced
twice, costs someone an afternoon.
