# Runbook: when deploys are blocked

Last reviewed: 2026-06

A deploy (`python3 deploy/deploy.py --component stacks`) runs pending migrations, then applies every
affected stack, environment by environment (`docs/runbooks/apply.md`). It stops on the first failure of
a component; inside the `stacks` component, a stack whose plan, check or apply fails is not applied,
and neither is any stack waiting for it under `after`. This runbook is for failures that are not about
your own change: the deploy fails for everyone, or for a stack you did not touch.

Incidents behind it: `docs/postmortems/2025-01-21-provider-upgrade.md`,
`docs/postmortems/2025-03-12-lock-table-outage.md`,
`docs/postmortems/2025-08-27-waiver-expired-mid-release.md`,
`docs/postmortems/2026-05-13-catalog-typo-blocked-deploys.md`.

## Rules

1. **Two failures with the same message, from different changes, are an incident.** Do not re-run your
   deploy a third time. Page team-platform on-call (`docs/runbooks/incident-response.md`). In 2026 four
   teams each spent an hour assuming a broken catalog was their own mistake.
2. **One owner.** Platform on-call owns a blocked deploy pipeline until it works again, whoever's change
   caused it. Teams with waiting changes tell the room what is waiting and how urgent it is; they do not
   fix the pipeline in parallel.
3. **Revert the cause first.** When the failure began with a merged change (a catalog edit, a planectl
   change, an upgrade), the first fix is reverting that change, unless the revert itself cannot apply
   (a removed provider version, a migration already run). A fix forward comes after deploys work again.
4. **Read the first failure, not the last.** A deploy's later failures are often consequences
   (`not applied: <stack> failed`). The first `FAIL`, `refused` or OpenTofu error names the cause.
5. **A refusal by a house gate is not an outage of the gate.** `H3-no-destroy`, a policy rule or an
   `H4-state-layout` failure means the gate did its job on a change that needs fixing. Unblocking means
   changing the change, or writing a reviewed waiver for a destroy that is really wanted; it never means
   making the gate pass by other means.
6. **Nothing that every stack reads is edited during the incident except to revert.** `catalog/`,
   `planectl/`, `gate/`, `policies/` and `bin/` make every stack affected (except a service's own catalog
   entry, which affects that service's stacks). A second edit there in an incident risks a second
   incident.
7. **The urgent change waits for the pipeline, not around it.** A tier 1 fix that is waiting is a reason
   to raise the incident's severity and to get the revert in faster; it is not a reason to apply stacks
   by hand from a laptop while the pipeline is broken.
8. **When it works again, run the waiting deploys one at a time**, in the order the commander gives, so
   that a second failure points at one change.

## Usual causes, by message

| Message | Usual cause | Where to read |
|---|---|---|
| `not valid YAML` on `catalog/...` | a syntax error in the catalog | `docs/runbooks/catalog-changes.md` |
| `Error acquiring the state lock` after 60 s | a run in progress, or a lock left by a finished run | `docs/runbooks/state-locks.md` |
| `the locked provider ... does not match`, or a provider not found in the mirror | lock files and the image's mirror disagree | `docs/runbooks/provider-upgrades.md` |
| `FAIL H3-no-destroy ...` in prod | a planned delete or replacement without a waiver | ADR 0003, `docs/runbooks/waivers.md` |
| `FAIL H5-migrations ... not applied` / stack refused | a pending migration names the stack | `docs/runbooks/state-operations.md` |
| a context module precondition | a service or environment missing from the catalog | ADR 0002, `docs/runbooks/catalog-changes.md` |
| `Unsupported attribute` on `module.<x>.outputs` | a reader of an output that no longer exists | ADR 0014 |

## After

A blocked pipeline gets a postmortem when it stopped deploys (ADR 0016), even with no customer impact.
