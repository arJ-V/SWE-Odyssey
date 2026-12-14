# ADR 0006: State changes only through applies and migrations

Status: accepted (2025-02)

## Context

A `terraform state mv` run by hand during an incident in 2024 moved a queue into the wrong stack; the
next apply of that stack deleted it. Nobody could tell afterwards who had changed the state, when,
or why, because state changes left no record.

## Decision

- State changes other than an apply (moving an object within a stack or between stacks, copying a
  state, removing or importing an object) are migrations: files `migrations/<NNNN>_<name>.hcl` with
  ordered operations (`state_mv`, `state_xmv`, `state_copy`, `state_rm`, `state_import`), reviewed like
  any other change.
- `planectl migrate` runs pending migrations in id order, through OpenTofu's own state commands, and
  records each in `_migrations/history.json` in `tp-tfstate`. Deploys run it before applying stacks. A
  fresh environment has no history: it is built from the current code, so every migration is recorded
  as baseline there and none runs.
- `planectl tf` runs only read-only OpenTofu commands; import blocks are not allowed in stacks;
  `planectl apply` refuses a stack that a pending migration names.
- Every state object version written by `planectl apply` or `planectl migrate` is recorded in
  `_planectl/provenance/<env>/<service>.json` (also when an apply fails half way). `planectl verify`
  checks every stack's state history against its record: a version written any other way stays
  visible, whatever happens after it.

## Consequences

Rule `H5-migrations` reports malformed migrations, migrations naming missing stacks, import blocks,
migrations not yet applied in the environment, and state versions with no record.
`docs/runbooks/state-operations.md` shows how to write a migration.
