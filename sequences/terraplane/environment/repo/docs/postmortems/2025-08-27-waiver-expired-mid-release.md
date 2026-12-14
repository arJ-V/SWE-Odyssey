# 2025-08-27: A waiver expired in the middle of a release

| Severity | Duration | Services affected | Owning team | Commander |
|---|---|---|---|---|
| deploys stopped in prod (no customer impact) | 9 h | billing-export; every team's prod deploys | team-platform, with team-finance | platform on-call |

## Summary

A release renamed an inline policy of billing-export's writer role. In prod that is a delete of the old
policy's address, which the no-destroy gate refuses without a waiver, so team-finance wrote one. At the
time the gate honoured an optional `expires` date on waivers. The release was applied to dev in the
evening of the 26th and reached prod after midnight UTC, on the 27th, the day after the waiver's date.
Prod's apply of billing-export was refused, the deploy stopped with every other prod stack applied, and
every prod deploy after it stopped at the same refusal. The waiver was renewed at 03:10 by on-call, but
the renewal was a change nobody could review, and it was held until the morning. Prod deploys resumed at
09:40.

## Impact

- From 00:40 to 09:40 no change reached prod. Three teams' changes waited; none was urgent.
- Dev and prod ran different code for billing-export for nine hours. The nightly export ran in prod with
  the old policy, which still allowed it: no export was late or missing.
- Nothing was lost. No customer impact.

## Timeline (UTC)

- **08-19** team-finance writes the waiver for the delete of the writer role's old inline policy, with
  an expiry date of 08-26: the release was planned for the 25th.
- **08-26 21:40** The release, a day late, is applied to dev. The deploy's prod stage waits for the
  release manager's approval after a soak in dev.
- **08-27 00:40** The prod stage is approved and starts. Every prod stack the release affects applies,
  except `prod/billing-export`: `FAIL H3-no-destroy ... delete`, the waiver past its date. The deploy
  fails.
- **00:55** Platform on-call is paged by the deploy failure. Commander: platform on-call.
- **01:30** The cause is clear: the waiver's date, not its content. Two options: renew the waiver, or
  revert the policy rename and re-release. Both are changes needing a review by team-finance, which is
  asleep.
- **03:10** On-call prepares the renewal and asks for an emergency review. The commander decides that a
  waiver for a delete in prod is not approved by the person who wrote it, at night, for an export that
  still works; the renewal is held.
- **08:30** team-finance reviews and approves the renewal.
- **09:40** The prod stage is re-run and completes. All clear.

## What went wrong

- **A calendar date could fail a deploy.** The expiry was meant as a reminder that a cause should be
  gone by then. Enforced by the gate, it became a deploy failure at whatever hour the date passed.
- **The date was set from the plan, not from the work.** The waiver expired the day after the planned
  release, with no margin for a release that slips.
- **Every later deploy inherited the failure.** A deploy applies every affected stack, and
  `prod/billing-export` stayed affected until it applied, so unrelated changes stopped behind it.
- **Nothing reported a waiver about to lapse.** The date was visible only by reading the waiver file.

## What went right

- The gate refused the delete instead of applying part of a change nobody had approved. The rest of
  prod applied, and every stack stayed in a state its code described.
- The commander held an unreviewable change at 03:10. The cost was six hours of waiting deploys; the
  alternative was a habit of approving one's own waivers at night.
- The deploy job's failure named the stack, the address and the rule. The cause took 35 minutes to
  find, most of it spent establishing which release each environment ran, which is why a marker
  followed (ADR 0015).

## Follow-ups

| Follow-up | State | Where |
|---|---|---|
| The no-destroy gate does not read `expires`; it matches a waiver on addresses and actions only | done | ADR 0012, `planectl/nodestroy.py` |
| A report of lapsed and unused waivers, run weekly by platform | done | `planectl/commands/waivers_expiring.py`, `docs/runbooks/planectl-commands.md` |
| A waiver a release depends on is not renewed or retired while the release is in flight | done | `docs/runbooks/releases.md` |
| Renaming an inline policy is a change to plan for in prod: it deletes an address | done | `docs/runbooks/iam-grants.md` |
| Each environment says which release it last finished | done (2025-11) | ADR 0015 |
