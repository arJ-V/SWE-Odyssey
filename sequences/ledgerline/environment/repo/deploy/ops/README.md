# Release steps

One-off changes to an environment's data that ship with a release (docs/adr/0013-release-steps.md):
`NNNN_<name>.py`, with `apply(log)` returning a short summary. The `ops` component applies the
steps this environment has not applied, in number order, after everything else is deployed, and
records each in `ops_applied`. `bin/ledgerctl ops list` shows the ledger.

- Take the next number after the highest one in `bin/ledgerctl ops list`; numbers are never reused.
- A step must be safe to run on any environment: it looks at what is there, not at what a
  particular environment held when it was written.
- A step that changes the ledger does so through the maintenance path (docs/adr/0018-maintenance-path.md),
  never by writing the tables itself.
- Steps applied on every environment are pruned from the tree; their record stays in `ops_applied`.
