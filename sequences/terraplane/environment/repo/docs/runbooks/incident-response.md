# Runbook: incident response

Last reviewed: 2026-10

For anyone paged about infrastructure, and for the incident commander. Why the process is what it is:
ADR 0016. Service-specific paging situations are in each service's runbook
(`docs/runbooks/service-<name>.md`); this runbook is what holds for all of them.

## Rules

1. **Declare early.** An incident is declared as soon as one of these holds: a tier 0 or 1 service
   (`catalog/services.yaml`) is degraded for customers; deploys are failing for a second team
   (`docs/runbooks/deploy-blocked.md`); data may be lost or exposed; or you are not sure. Declaring costs
   a room and a page; not declaring cost the 2025 lock-table outage 85 minutes
   (`docs/postmortems/2025-03-12-lock-table-outage.md`).
2. **Severity is the highest tier affected.** Tier 0 or 1 pages at any hour; tier 2 is working hours
   unless customers cannot pay or sign in. The commander may raise it; nobody lowers it while the
   incident is open (ADR 0016, ADR 0017).
3. **One commander, handed over out loud.** The first person paged is commander. A handover is said in
   the incident room ("you are commander now"), acknowledged, and noted in the timeline. The commander
   coordinates and keeps the timeline; others type.
4. **Announce before you act.** Every action on infrastructure (an apply, a migration, a lock removal,
   a redeploy, a change to anything the bootstrap component owns) is announced in the room, with the
   stack or object, before it is taken, and confirmed after. Two people never work on the same stack at
   once; the commander decides who.
5. **Changes are ordinary changes, with a short review.** A stack is changed with `bin/planectl apply`
   on a plan a second person has read; state changes are migrations (ADR 0006,
   `docs/runbooks/state-operations.md`). The incident does not lift the no-destroy gate: a waiver written
   in an incident is reviewed by the owning team like any other (`docs/runbooks/waivers.md`).
6. **Revert before you fix forward**, when the incident started with a change and the revert is known
   to apply cleanly. A revert restores code that ran; a forward fix is new code written under pressure.
   The exception is a revert whose plan destroys or replaces something; then the commander decides with
   the owning team.
7. **Never apply a plan you cannot explain line by line**, in any environment, in an incident or not.
   An unexplained line in a plan is a second incident until it is explained.
8. **Keep reports out of the room's permanent record.** Outputs of `planectl inventory`, `drift` or
   `keys report` help during the incident; they are not pasted into the postmortem or committed
   (`docs/runbooks/planectl-commands.md`, ADR 0016).
9. **The commander ends the incident**, when customers are served normally and deploys work, and names
   the owner of the postmortem before the room closes (`docs/runbooks/postmortems.md`).

## Who to page

| Situation | Page |
|---|---|
| A service degraded | its owner's on-call (catalog `owner`), then the service runbook's escalation table |
| Deploys failing for more than one team, `planectl` failing for everyone | team-platform on-call |
| State bucket, lock table, apply journal or deploy events queue | team-platform on-call |
| A plan shows a replacement in prod nobody expects | team-platform on-call; stop the deploy first |
| A role granted another environment's objects, or data that may be exposed | the owning team and team-security |
| A function outside this repository affecting ours (concurrency, quotas) | team-platform, who finds its owner |

## First questions in the room

The commander gets answers to these before anyone changes anything:

- Which release does each environment run? The release markers, `/tp/<env>/platform/release` (ADR 0015).
  Different markers mean a release is in flight or stopped half way (`docs/runbooks/releases.md`).
- What changed last? The last deploys, and the apply journal's latest events if security can read them
  for you (`tp-apply-journal`; only security reads it).
- Which services are affected, and what is their tier?
- Is anyone already acting on a stack? (Rule 4.)

## Incident and the house rules

The house rules hold during incidents for the same reason they hold otherwise: each one exists because
of an incident in which someone skipped a check under pressure. In particular:

- `planectl tf` stays read-only; there is no "just this once" `tofu state` command (ADR 0006).
- A lock is removed only as `docs/runbooks/state-locks.md` says.
- A protected environment's no-destroy gate is satisfied by a reviewed waiver, never bypassed.
- A deploy that the gate refuses is a deploy the gate was right to refuse until someone shows otherwise.

## After

- The postmortem's owner writes it within five working days (`docs/postmortems/README.md` has the
  format). The commander reviews it with the owning team and team-platform.
- Every follow-up that becomes a rule names the file that holds it.
