# Runbook: releases

Last reviewed: 2026-09

A release is one run of the deploy over every environment in catalog order: `bootstrap`, then
`stacks` (pending migrations, then the affected stacks), then `release`, which writes the release's name
into each environment's marker, `/tp/<env>/platform/release` (`deploy/components/release.py`,
ADR 0015). Between environments the release pipeline waits for the release manager's approval after a
soak in the earlier environment. Incidents behind these rules:
`docs/postmortems/2025-08-27-waiver-expired-mid-release.md`,
`docs/postmortems/2025-03-12-lock-table-outage.md`.

## Rules

1. **A release is in flight from its first apply to its marker.** While it is, the markers of the
   environments differ, or a deploy has failed after applying something. A release in flight is
   finished or rolled back before the next one starts; two releases are never in flight at once.
2. **Nothing a release in flight depends on changes until it lands.** In particular a waiver its prod
   apply will need is not renewed, edited or retired in the meantime, whatever its `expires` date says
   (ADR 0012), and a module version its stacks call is not deprecated or removed.
3. **A release that stops half way is finished or reverted the same working day.** Dev ahead of prod
   overnight is accepted only when the commander decides it (`docs/runbooks/incident-response.md`); then
   the decision and the reason go into the timeline.
4. **The marker is the release pipeline's.** It is never set by hand, not even to "correct" it after a
   partial deploy. A marker that disagrees with what ran is fixed by a deploy that reaches the end.
5. **The release window is for releases.** From the first apply until the last marker is written, no
   scheduled `verify --all` or `planectl drift` runs, no provider upgrade is merged
   (`docs/runbooks/provider-upgrades.md`), and no catalog change is merged
   (`docs/runbooks/catalog-changes.md`). They plan every stack, take every lock, or make every stack
   affected.
6. **Freezes are per service and in the service's runbook.** Checkout's sales freezes are an example
   (`docs/runbooks/service-checkout.md`). A freeze stops applies of that service's stacks to prod except
   to fix an incident; it does not stop other services' releases.
7. **A release's plans are read before its prod stage is approved.** The soak in dev is not a review of
   prod's plans: every prod stack the release affects is planned (`bin/planectl verify` plans the
   affected stacks) and its non-empty plans are explained.
8. **Rolling back is a new release.** The previous code, merged as a revert, deployed through the same
   pipeline. There is no "apply the old plan": a saved plan is stale as soon as anything has been applied.

## Signs a release is in flight

- `aws ssm get-parameter --name /tp/<env>/platform/release` differs between environments.
- The release pipeline shows a stage waiting for approval, or a failed stage.
- `bin/planectl verify` on the main branch shows affected stacks with non-empty plans in an environment
  the release has already passed (it may have failed there).

## Who

| Role | Does |
|---|---|
| Release manager (rotating, team-platform) | approves each environment's stage after reading its plans; decides to stop |
| Owning teams | read the plans of their stacks in the release; are reachable during their stacks' prod stage |
| Platform on-call | owns the pipeline when a stage fails (`docs/runbooks/deploy-blocked.md`) |
