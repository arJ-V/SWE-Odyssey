# ADR 0001: Stacks compose published, immutable house modules

Status: accepted (2024-03), amended by ADR 0007 (v1 deprecated)

## Context

Before the registry, stacks declared resources directly and copied blocks from each other. Two
stacks that looked the same drifted apart, a fix to one bucket's settings never reached the others,
and a module edited in place changed every caller's plan at once, including prod's, without anyone
having reviewed that change for prod.

## Decision

- Stacks declare no resources and no data sources of their own: only `terraform`, `provider`,
  `variable`, `module`, `moved`, `removed`, `locals` and `output` blocks. Everything else lives in a
  house module.
- A module version is a directory `modules/<name>/v<major>.<minor>/` with `main.tf`, `variables.tf`
  and `outputs.tf`.
- A version is published with `bin/planectl module publish <name> <version>`, which records the
  sha256 of the directory's files in `modules/registry.lock`. A stack may only call published
  versions, by relative path (`source = "../../../modules/<name>/<version>"`).
- **Published versions are immutable.** A change to a module is a new version directory, published,
  and each caller moves its `source` to it when its owner is ready. Nothing edits a published
  directory; the gate compares every directory with its published hash.
- `status: deprecated` in the lock marks versions new code must not use; calling one is a warning.

## Consequences

`bin/planectl verify` reports (rule `H1-registry`) a stack block other than the allowed ones, a call of
an unpublished version, a directory that is not published or whose files differ from the published
hash, and a published version whose directory is gone. Releasing a module is described in
`docs/runbooks/module-release.md`.
