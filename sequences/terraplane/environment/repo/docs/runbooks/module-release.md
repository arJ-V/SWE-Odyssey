# Runbook: releasing a module version

Published module versions never change (ADR 0001).

- A change to a module is a new version directory, `modules/<name>/v<major>.<minor>/` (a new major when
  callers have to change their inputs), with `main.tf`, `variables.tf` (with descriptions) and
  `outputs.tf`.
- A new version manages every value it sets: no `ignore_changes` on an attribute the module configures.
  Values on-call tunes live come in as inputs, and each caller states in its settings the value that runs
  (`docs/runbooks/apply.md`, "Live tuning").
- `bin/planectl module publish <name> <version>` records the hash of the directory in
  `modules/registry.lock`; publishing an existing version with other contents is refused.
- `bin/planectl verify` fails when a published directory differs from its hash, a published version has
  no directory, or a stack calls an unpublished version.
- Callers move to a new version when their owners are ready. A new version can change its callers'
  resource addresses or computed values; a caller's move must not destroy or recreate anything that
  exists (ADR 0003).
- Old versions stay published while anything calls them. A family being retired is marked
  `"status": "deprecated"` in the lock (callers then warn); its directories and lock entries go once no
  stack calls them.
