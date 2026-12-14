# ADR 0007: Provenance

Status: accepted (2025-10)

## Decision

Every training step records the document keys it consumed, in row order, in `lm.run_steps(run,
step, doc_keys)`. Every training loop calls `provenance.record` (gate: `H4-provenance`). Provenance
answers "which runs read this document, and at which steps"; `lmctl runs steps <run>` prints it.

A run's log (`lmctl runs log`) is an artifact written when the run stops; it repeats each step's
loss and documents and records what happened to the run (mixture reloads, resumes).

Lineage (ADR 0002, `lmctl ckpt lineage`) says which sets a checkpoint's runs read; provenance says
which documents of them, when. Policies that ask "was this checkpoint trained on X" use lineage
(docs/policies/takedowns.md).
