# Glossary

**Attempt.** One request for a delivery: first, retry, probe, release or replay. Recorded in
`delivery_attempts` with its outcome.

**Audit trail.** `audit_log`: every outbox row, copied by the change relay. What changed, when, and the
change's data (ADR 0001). Exported to tenants' SIEMs (ADR 0013).

**Breaker.** An endpoint's circuit breaker: closed (sending), open (holding), half-open (one probe out).
ADR 0004. A **breaker policy** overrides which outcome classes count against one endpoint, until a time
(ADR 0015).

**Change relay.** The dispatcher loop that copies outbox rows into the audit trail and broadcasts
configuration changes.

**Claim.** How the dispatcher picks which due deliveries to hand to workers (ADR 0002). Only
`internal/dispatch/claim.go` claims.

**Claim mode.** A live setting: how the claim shares dispatching between tenants (ADR 0002).

**Console.** The operator's API and `relayctl` commands for live configuration: plans, quotas,
expedite lanes, breaker policies, tenants, keys (ADR 0011).

**Delivery.** One event for one subscription: the unit that is sent, retried, held, and ends succeeded
or dead.

**Dispatch log.** `dispatch_log`: one row per delivery handed to a worker, in order (ADR 0002). What
metering bills from.

**Due.** A delivery whose `next_attempt_at` is at or before the platform clock.

**Endpoint.** A tenant's URL, with its signing secret, retry tier and breaker.

**Event.** What a producer published: a type, a JSON body, when it happened.

**Expedite lane.** A tenant served first, within a bound, until a time (ADR 0014).

**Fan-out.** Turning an event's outbox row into one delivery per live subscription.

**Held.** A due delivery waiting for its endpoint's breaker to close.

**Import.** A history backfill through `Events.Import`, paced per import (ADR 0017).

**Lease.** A row of `singletons` a process holds to do work only one process may do (ADR 0010).

**Ops step.** A numbered change a release makes to live data, applied once per system and recorded in
`ops_applied` (ADR 0009).

**Outbox.** `outbox_events`: the record of a change, written in the transaction that made it (ADR 0001).

**Plan.** What a tenant pays for; its weight is the tenant's dispatch weight at setup (ADR 0002).

**Platform clock.** Business time: one clock in the database that moves only when advanced (ADR 0007).
Real time is the host's clock, for leases and timeouts.

**Portal.** The customer dashboard's API, `relay-portal` (ADR 0019).

**Probe.** The one held delivery sent when a breaker goes half-open.

**Quota.** A tenant's `tenant_quotas` row: its dispatch weight, in-flight ceiling, expedite lane and the
note saying why.

**Rehearsal.** `relayctl deploy --rehearse REF`: the release at REF deployed to a copy of production,
then upgraded to the working tree.

**Release.** `relayctl deploy` on top of the previous release's database and streams (ADR 0009).

**Replay.** Sending a past delivery again, now, under the replay rule (ADR 0003). A **replay job** does
it for a window (ADR 0016).

**Retry tier.** An endpoint's retry schedule: `standard` or `patient` (ADR 0006).

**Sealed value.** A secret stored encrypted, bound to its row (ADR 0008).

**Sender.** `internal/delivery.Sender`: the only code that makes a request to a receiver (ADR 0003).

**Sink.** A tenant's SIEM destination for its audit trail (ADR 0013).

**Subscription.** A tenant's choice to send its events to one of its endpoints.

**Tenant.** A customer of relaybox.

**Usage day.** One tenant's billed dispatches on one platform day (ADR 0012).

**Weight.** How large a share of dispatching a tenant gets when tenants compete (ADR 0002).
