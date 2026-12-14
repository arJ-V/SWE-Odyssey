# ADR 0006: Namespaces and sandboxes

Status: accepted (2025-12). Changelog at the end.

## Context

The only realistic test of a consumer change is against the topics production holds: its writer
versions, its retained history, its groups. Running a work-in-progress consumer in a production
group moves production's offsets; running it against a hand-made topic tests only what we thought
of.

## Decision

1. **Every name goes through `pkg/topics`**: `topics.Topic`, `topics.Group`, `topics.DLQ`,
   `topics.Subject`. With `SY_NAMESPACE=ns` they become `ns.<name>`. Code never writes a topic or
   group name as a literal; a consumer's group and topics are its entry in `deploy/services.yaml`.
2. **A sandbox** (`streamctl sandbox create`) is a namespace with a copy of production:
   - database `sy_sbx_N`, copied from the template `streamyard_production`: the database as the
     environment was restored, before anyone's changes;
   - every production topic copied to `sbxN.<topic>` partition by partition, so offsets, keys,
     values, headers and timestamps are the same as production's at the moment of the copy;
   - every production group's committed offsets copied to `sbxN.<group>`;
   - schemas registered in the sandbox go to `sbxN.<subject>` at production's compatibility
     level (ids are global, so readers need nothing).

   Point anything at it with `export SY_NAMESPACE=sbxN PGDATABASE=sy_sbx_N` (create prints the
   line). `streamctl deploy`, `up`, `inspect`, `groups`, `replay` and `verify-sink` all honour it.
   At most two sandboxes are live at a time: each holds a full copy of the data in the services'
   memory. `streamctl sandbox drop N` removes one.
3. **Rehearsal.** `streamctl deploy --rehearse <ref>` creates a sandbox, deploys `<ref>` there,
   then the working tree on top: the release as an upgrade (ADR 0005).
4. **Never run work in progress in a production group** (ADR 0014).

## Gate

`C2-names`: no Go string literal is a topic or group name of `topics/topics.yaml`,
`deploy/services.yaml` or `deploy/dlq.yaml` (outside `pkg/topics`).

## Changelog

- 2025-12: namespaces.
- 2026-03: sandboxes copy group offsets; at most two live.
