# ADR 0017: A service's tier decides who is paged and what the gate asks of it

Status: accepted (2026-09)

## Context

The catalog has had a `tier` per service since ADR 0002, with a one-line comment: "0 platform, 1 money
or security, 2 product; decides who gets paged, not what is deployed" (`catalog/services.yaml`). Two
things changed in 2026. The service count doubled, and every new team asked which tier it was and what
that meant beyond paging. And the policy gate gained its first rule that depends on the tier
(`SQS-DLQ-001`, `policies/dlq.rego`), which made "not what is deployed" untrue.

## Decision

The tier means the following, and nothing else.

| Tier | Services of this kind | Paging | What the gate asks |
|---|---|---|---|
| 0 | the platform every service depends on (`platform`) | owners paged at any hour | every rule; queues have a dead-letter queue |
| 1 | money and security: payments, prices, orders, sign-in, fraud, reconciliation, audit | owners paged at any hour | every rule; queues have a dead-letter queue |
| 2 | product features a customer can live without for an hour | owners alerted in working hours | every rule except the dead-letter queue rule |

- **"Paged" is tier 0 or 1**, defined once in `policies/lib/catalog.rego` (`paged if tier <= 1`) and
  used by every rule that depends on paging. No rule compares a tier with a number of its own.
- **Tier rules are about failure handling, never about naming or tagging.** A rule that depends on
  the tier asks for something that turns a stuck consumer into an alarm (a dead-letter queue) or
  otherwise makes a failure visible to whoever is paged. Everything else applies to every tier.
- **A tier 2 service that chooses not to have what a paged service must** says why on its service page.
  Email's digest queue has no dead-letter queue, for reasons its page gives
  (`docs/services/email.md`, "No dead-letter queue").
- **The tier is the owning team's statement, agreed with the incident process** (ADR 0016). Raising a
  tier is an ordinary catalog change. Lowering one is reviewed by team-platform and the owning team's
  manager, because it changes who wakes up.
- **The tier is not a deploy order or a protection.** Protection belongs to environments
  (`catalog/environments.yaml`, ADR 0003); the apply order to `after` (ADR 0004).

## Consequences

- A tier change makes the service's stacks affected (`docs/runbooks/apply.md`: a change to the
  service's catalog entry), so a raise from 2 to 1 meets `SQS-DLQ-001` on the next plan of each of its
  queues. Because the gate judges only what a plan creates or updates (`policies/README.md`), a queue the
  plan leaves alone is judged at its next change; the raise is planned with the queues it affects.
- The tier sets an incident's first severity (ADR 0016) and the escalation tables of every service
  runbook.
- Cost allocation does not use the tier (ADR 0010).

## Alternatives considered

- **A tier per resource.** Rejected: paging is per team and service, not per queue.
- **More tiers.** Rejected: there are two answers to "who wakes up" and the gate asks one extra thing of
  services that page. A third answer would need a third on-call rota.
