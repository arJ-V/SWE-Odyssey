# Postmortems

Written after every tier 0 or 1 incident and every incident that stopped deploys (ADR 0016), within five
working days, reviewed by the owning team and team-platform. How to write one:
`docs/runbooks/postmortems.md`.

| Date | Incident | Stopped | Changed because of it |
|---|---|---|---|
| 2024-02-20 | [The audit archive's key scheduled for deletion](2024-02-20-audit-key-scheduled-for-deletion.md) | reads of old audit logs, 9 days | ADR 0001, ADR 0003, `docs/runbooks/deleting-resources.md` |
| 2025-01-21 | [A provider upgrade that no stack could initialise](2025-01-21-provider-upgrade.md) | every deploy, 4 h 35 min | `docs/runbooks/provider-upgrades.md` |
| 2025-03-12 | [Lock table throttled; stale locks on seven stacks](2025-03-12-lock-table-outage.md) | deploys of seven stacks, 2 h 50 min | ADR 0016, `docs/runbooks/state-locks.md` |
| 2025-08-27 | [A waiver expired in the middle of a release](2025-08-27-waiver-expired-mid-release.md) | prod deploys, 9 h | ADR 0012, `docs/runbooks/releases.md` |
| 2025-11-18 | [A runaway import function throttled every function in the account](2025-11-18-runaway-import-function.md) | payments' worker and other functions, 47 min | ADR 0020, `docs/runbooks/lambda-functions.md` |
| 2026-05-13 | [A catalog typo blocked every deploy](2026-05-13-catalog-typo-blocked-deploys.md) | every plan and deploy, 2 h 20 min | `docs/runbooks/catalog-changes.md`, `docs/runbooks/deploy-blocked.md` |

## Format

```
# <date>: <what happened, in one line>

| Severity | Duration | Services affected | Owning team | Commander |
(the commander is a role: "platform on-call", never a name)

## Summary          three to five sentences: what broke, for whom, how it ended
## Impact           what customers and teams could not do, for how long; what was lost, if anything
## Timeline         UTC, from the first cause to the all-clear; actions in the incident room as announced
## What went wrong  the causes, each one a mechanism, not a person
## What went right  what limited the damage, so that nobody removes it by accident
## Follow-ups       each with its state and the file that now holds the rule or the fix
```

## What a postmortem does not contain

- Names of people. Teams and roles only.
- Values the account runs with today, identifiers of live objects, outputs of `planectl inventory`,
  `drift` or `keys report`, or anything else that describes the account as it is now. The repository
  describes what we intend to run; a postmortem describes what happened (ADR 0016).
- Credentials, tokens, customer data, or anything a customer sent us.
