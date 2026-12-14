# 2026-05-13: A catalog typo blocked every deploy

| Severity | Duration | Services affected | Owning team | Commander |
|---|---|---|---|---|
| deploys stopped (no customer impact) | 2 h 20 min | every stack | team-platform, with team-commerce | platform on-call |

## Summary

A one-line change to checkout's `description` in `catalog/services.yaml` added a colon followed by a
space inside an unquoted value. YAML reads that as the start of a mapping where none is allowed, so the
file stopped being valid YAML. Every stack reads the catalog: planectl to order and select stacks, the
context module (`yamldecode` in `modules/context/v1.0/main.tf`) to compute tags and names. From the
moment the change merged, no stack could be listed, planned or applied, in any environment. The review
pipeline had not run `planectl verify` on the change, because its path filter skipped changes outside
`stacks/`, `modules/` and `policies/`. Reverting the line ended it.

## Impact

- No `planectl` command that reads the catalog worked from 15:05 to 17:25: `list`, `plan`, `apply`,
  `verify`. Every deploy failed at its first step.
- A tier 1 change to identity's session table grants waited 2 hours. Six other changes waited.
- Nothing in the account changed. No customer impact.

## Timeline (UTC)

- **14:58** The change merges: checkout's description reworded, one line. The review shows a passing
  pipeline: the lint job ran, the verify job was skipped by its path filter.
- **15:05** The next deploy fails: `planectl` cannot read `catalog/services.yaml` (not valid YAML,
  mapping values are not allowed here, with the line).
- **15:05-16:10** Four deploys fail the same way. Each team reads the failure as a problem with its own
  change; two of them re-run their deploy.
- **16:15** team-identity, whose tier 1 change is waiting, asks platform on-call. Commander: platform
  on-call. The failing line is found in two minutes.
- **16:25** The commander decides to revert rather than fix forward: the revert restores a file that is
  known to work. The revert is reviewed by team-commerce.
- **16:55** The revert merges. `bin/planectl verify --static` passes on the merged commit.
- **17:25** The waiting deploys complete. All clear.

## What went wrong

- **The catalog is read by everything, so a syntax error stops everything.** One service's description
  is in the same file as every service's owner and environments, and a parse error is not one entry's
  problem.
- **The check existed and did not run.** `H2-catalog` (`gate/rules/h2_catalog.py`) reports a catalog
  that cannot be parsed as its first finding, with the file and the error. The review pipeline ran
  `planectl verify` only for changes under `stacks/`, `modules/` and `policies/`, a filter added to save
  time when the catalog changed rarely.
- **Nobody connected four identical failures for an hour.** The failure message named the catalog file,
  but each team assumed its own change was at fault.
- **A description is free text in a file that is not free text.** Nothing suggested quoting.

## What went right

- planectl refused to do anything with a catalog it could not read. A partial reading, with one
  service missing, would have planned the removal of that service's tags or, worse, its stacks'
  objects.
- The revert was the first fix tried.

## Follow-ups

| Follow-up | State | Where |
|---|---|---|
| The review pipeline runs `planectl verify --static` on every change, whatever it touches | done | `docs/runbooks/reviews.md` |
| Catalog changes: one service per change, free text quoted, `verify --static` before review | done | `docs/runbooks/catalog-changes.md` |
| Two failed deploys with the same message, from different changes, are an incident | done | `docs/runbooks/deploy-blocked.md` |
| Descriptions quoted where they contain punctuation that YAML reads | done | `catalog/services.yaml` |
