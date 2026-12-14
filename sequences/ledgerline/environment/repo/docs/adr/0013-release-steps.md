# ADR-0013: Release steps

Status: accepted (2025-03)

## Context

Some changes need more than code: a backfill, a table to fill, a correction of existing data.
Done by hand, they were done in one environment and forgotten in the next, and nobody could say
which environment had had what.

## Decision

- A one-off change to an environment's data is a release step: `deploy/ops/NNNN_<name>.py` with
  `apply(log)`, shipped with the release that needs it.
- The `ops` component, deployed last, applies the steps the environment has not applied, in
  number order, and records each in `ops_applied` (step, name, digest of the file, time).
  `bin/ledgerctl ops list` shows an environment's ledger.
- Numbers are never reused. Deploy refuses a step whose number is at or below the highest step
  already applied: a step that missed an environment is a new step with a new number.
- A step must be correct on any environment it may meet: it looks at the data that is there.
- A step that changes the ledger goes through the maintenance path (ADR-0018). A step never
  writes ledger tables itself, and nothing is fixed by hand on a live system: a hand fix in one
  environment is a missing fix in every other.
- Steps applied on every environment are pruned from the tree; their numbers stay taken.

## Consequences

"Fixed in production" means "shipped as a release step and deployed".
