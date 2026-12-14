# Runbook: platform on-call

Last reviewed: 2026-11

For team-platform's on-call. The platform service is tier 0 (`catalog/services.yaml`): you are paged at
any hour. What you own: the platform stacks (`docs/services/platform.md`), what the bootstrap and
stacks deploy components create outside OpenTofu (the state bucket, the lock table, the apply journal,
the deploy events queue), the deploy pipeline when it is blocked, and the tooling every team uses
(`planectl`, the gate, the house modules, the policies).

## Rules

1. **You are commander of a blocked pipeline** until it works again, whoever's change caused it
   (`docs/runbooks/deploy-blocked.md`, rule 2). Hand over out loud if a team's own incident needs you
   elsewhere.
2. **You are the only one who removes a state lock**, after confirming its run has ended
   (`docs/runbooks/state-locks.md`). Teams that ask you to "just clear it" are told what you are checking
   and how long it will take.
3. **The state bucket is never edited by hand.** No object, version or delete marker under `tp-tfstate`
   is written, copied or deleted outside `planectl apply` and `planectl migrate` (ADR 0006). A state
   problem is solved with a migration, reviewed, even at night; if it cannot wait for a review, the
   incident's commander and a second member of team-platform agree on it in the incident room first.
4. **The apply journal is security's.** You never read from it, purge it, or change its attributes; the
   deploy role can only send to it, and that is deliberate. If security needs it for an incident, they read
   it. A journal that does not receive events is a page to team-security as well as to you.
5. **Tooling fixes are ordinary changes.** A bug in `planectl`, the gate or a policy that blocks deploys
   is fixed by a reverted change or a reviewed fix; a change under `planectl/`, `gate/`, `bin/` or
   `policies/` makes every stack affected, so its deploy plans everything. Never patch the tool on the
   workstation image by hand.
6. **A gate that refuses is presumed right.** When a team says the gate is wrong, read the finding
   with them before anything else. A real false positive is fixed in the rule, with a test that fails
   before the fix (`policies/README.md`, "Writing a rule"); never by a waiver or an exception for one
   stack. Rules name no environment and no service (ADR 0005).
7. **Module releases are not done on call.** A fix that needs a new module version waits for working
   hours unless it is the revert of a version that is causing the incident; then callers move back to the
   previous version, which is still published (ADR 0013).
8. **Every page gets a line in the on-call log**, and every incident that stopped deploys a postmortem
   (ADR 0016).

## When you are paged

**Deploys fail for several teams.** `docs/runbooks/deploy-blocked.md`: read the first failure; revert the
cause if a merged change began it.

**`Error acquiring the state lock` on stacks nobody is applying.** `docs/runbooks/state-locks.md`. Check
the lock table's own health before removing anything: throttling or errors on the table mean the next
run will leave the same locks.

**`FAIL H5-migrations ... was not written by planectl apply or migrate`.** A state object version with no
provenance record (ADR 0006). Do not apply the stack. Find out who wrote it and how from the bucket's
version history and the apply journal (through security). The fix is a reviewed change that makes the
code and the state agree again, recorded by planectl.

**The workstation image cannot initialise stacks.** A provider or OpenTofu mismatch:
`docs/runbooks/provider-upgrades.md`. The image's mirror and the stacks' lock files must agree; fix the
one that changed last.

**A team reports a plan that replaces something in prod nobody changed.** Stop that stack's deploys. Read
the plan with the team; find the change or the module version that causes it. A replacement nobody can
explain is not waived.

**An alarm on the alerts topic itself** (no messages delivered, the topic's integrations failing). The
topic is `tp-<env>-platform-alerts`; its subscriptions belong to the paging and chat-ops integrations,
outside this repository. Check them before the topic.

**The account's shared limits** (Lambda concurrency, an API's rate limit) exhausted by one function or
service: `docs/runbooks/lambda-functions.md`, "When a function runs away". Find the owner; the fix is
theirs, through their pipeline or stack.

## Escalation

| Situation | Who next |
|---|---|
| A state object damaged or unreadable | team-platform lead; a second team-platform engineer in the room |
| The apply journal not receiving events | team-security on-call |
| A role granted another environment's objects | the owning team and team-security |
| A managed service of AWS degraded | the incident's commander decides whether to stop deploys until it recovers |
| You are not sure | declare an incident (`docs/runbooks/incident-response.md`, rule 1) |

## Handover

At the end of a shift: open incidents and their commanders, locks removed (which and why), deploys
waiting, and anything you postponed to working hours, in the on-call log.
