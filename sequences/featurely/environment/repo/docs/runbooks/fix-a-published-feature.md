# Runbook: fixing a published feature

A published version (`registry/registry.lock` has its entry) is immutable in meaning (ADR 0001):
whoever pinned it keeps getting what it was published as.

- **Wrong values for the documented meaning** (a bug in its SQL or its handler), or **data that moves**
  in the online store (its slot changes): the fix keeps the version. It is recorded as an amendment of
  the version's lock entry, never as an edit of the lock, and it has to reach what is already stored,
  not only what is computed from now on.
- **Another meaning** (another window, another definition): a new version beside the old one
  ([new-feature.md](new-feature.md)); consumers move to it when they choose.
- A moved slot is announced to Risk: their order service reads the slot.

`bin/featctl validate` and deploy refuse a published version that differs from its lock entry
(runbooks/on-call.md).
