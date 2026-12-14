# Runbook: the store

* `lmctl store usage`: bytes, capacity (advisory) and percent, per bucket.
* `lmctl store ls <prefix>`: objects with their sizes and times.
* `lmctl store gc --dry-run`: what retention would delete (docs/policies/retention.md).
* Rehearsal buckets are named `nanolm--rh-<id>`; `lmctl deploy --rehearse` removes its own.

Writes go through `nanolm.registry.artifacts.put()` (ADR 0002). Deletions are jobs.
