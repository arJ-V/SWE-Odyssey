# ADR 0006: Feature flags

Status: accepted, June 2024

## Decision

A flag is declared in `config/flags.yml` with its `name`, `owner` (the team) and `description`, and
read with `Crateline::Flags.enabled?(:name, customer)`. Flags are per customer: `feature_flags` has
one row per customer and flag, off unless turned on. `bin/shiftctl deploy --component flags` adds the
missing rows for every declared flag. Reading an undeclared flag raises.

`bin/shiftctl verify` fails (rule F1) on a flag the code reads that `config/flags.yml` does not
declare, and on a declaration without owner or description.
