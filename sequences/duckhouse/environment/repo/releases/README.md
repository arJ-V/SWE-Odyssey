# Release steps

Changes to relations that already hold production rows ship here, as numbered steps that run once per
warehouse: `bin/dh deploy` applies the steps the ledger (`ops.releases`) does not have yet and records
each one. The rule and its reasons: `docs/adr/0008-release-steps.md`; how to write and rehearse a step:
`docs/runbooks/releases.md`.

- `NNNN_<what>.sql`: SQL, run in one transaction. `-- phase: pre` (the default) runs before the models
  are built, `-- phase: post` after.
- `NNNN_<what>.yml`: a dh operation, `op: backfill` (`fact`, optional `from`; post by default) or
  `op: drop` (`relation`; pre by default).

Numbers only go up: a new step takes a number above the highest the ledger holds (`bin/dh releases`).
Steps applied everywhere are pruned from this folder; their numbers are never reused. An applied step
is never edited.
