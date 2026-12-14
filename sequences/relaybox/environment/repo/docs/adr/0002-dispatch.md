# ADR 0002: Dispatching, fairness and delivery states

Status: accepted (2025-05), amended (see History). Gate: H5-claim-path, H5-dispatch-log.

## Delivery states

A delivery is `pending` (due at `next_attempt_at`), `in_flight` (handed to a worker), `scheduled`
(failed; its next attempt is due at `next_attempt_at`), `held` (its endpoint's breaker is not
closed; ADR 0004), `succeeded` or `dead`.

Moves between states are guarded: the trigger `deliveries_state_guard` (migration
`0003_delivery_states.sql`) allows only the pairs listed in `delivery_transitions` (a NULL
`from_state` is a state a delivery may start in) and refuses anything else with SQLSTATE `RB001`,
`illegal delivery transition <from>-><to>`. A new state is a value added to the enum
`delivery_state` and the transitions that lead into and out of it, each added by a migration.

## Fair dispatch

Tenants share dispatching. Only `internal/dispatch/claim.go` selects dispatchable deliveries, in one
of two modes. The mode is a live setting, the `claim_mode` row of `dispatch_settings`, which every
dispatcher process reads before each claim (without the row: `fair`); like any live change it is
made by an ops step (ADR 0009). `relayctl dispatch status` shows it.

- **fair** (the standard): every cycle, each tenant with due work gets a claim of `quantum ×
  weight` deliveries, in the order they became due, taken with `FOR UPDATE SKIP LOCKED` inside a
  per-tenant `LATERAL` subquery, so any number of dispatcher processes can claim at once; what a
  tenant does not use carries over to the next cycle (deficit round robin). A tenant's weight is in
  its `tenant_quotas` row, set from its plan's weight (table `plans`; at setup **basic 1, pro 2,
  enterprise 3**, internal tenants 1; operators manage plans with the console, ADR 0011). An
  operator may give a tenant another weight, for its contract, with the reason as the quota's note
  (`relayctl quotas set T --weight N --note ...`; `relayctl quotas history T` lists every change).
  A tenant without a `tenant_quotas` row is not served. Expedited tenants (ADR 0014) are served first,
  within their bound.
- **batch**: one batch of the 500 deliveries due longest, served until it is empty, then the next.
  Cheaper per cycle, but a tenant whose work became due later waits behind the whole batch, and it
  is not safe with more than one dispatcher process.

Each dispatcher process has at most `RELAY_MAX_IN_FLIGHT` (64) deliveries in flight.

## The dispatch log

Every dispatch, a delivery handed to a worker, appends one row to `dispatch_log (seq, tenant_id,
delivery_id, kind, instance)`. The log is the record of what was actually sent to a receiver:
billing counts it and `relayctl fairness-report --since <seq>` summarizes it per tenant. A delivery
that is decided not to be sent (expired, cancelled, or otherwise skipped) never gets a
`dispatch_log` entry and never consumes a fairness quantum. A job is never published without its
log entry.

## Pausing

`Admin.PauseDispatch` (`relayctl dispatch pause`) stops all dispatching: no delivery is handed to a
worker until `Admin.ResumeDispatch`. Work that comes due meanwhile waits and is dispatched fairly
after the resume.

## History

- 2025-05: fair mode, with quota rows made at tenant setup.
- 2025-11: the claim mode became a live setting (`dispatch_settings`), changed by ops steps.
