# ADR 0008: Release steps and the ledger

Status: accepted (2026-05)

## Context

Until May 2026 every release rebuilt the warehouse from scratch. That stopped being possible when
Siskin's landing window arrived (ADR 0007): the product facts' older rows exist only in production. A
release now builds on production's warehouse, so anything that must change rows already stored (a
re-key, a repair, a dropped relation) needs a way to run exactly once, in order, everywhere.

dbt does not help here: it never drops the relation of a model that was deleted, and a hook runs on
every build, not once.

## Decision

- A change to a relation that already holds production rows ships as a **numbered release step** in
  `releases/` (`NNNN_<what>.sql`, or `NNNN_<what>.yml` for a dh operation: `backfill`, `drop`).
- `bin/dh deploy` applies the steps the ledger (`ops.releases`) does not have, in number order, and
  records each with its number, name and sha256. A step declares its phase: `pre` steps run before the
  models are built, `post` steps after.
- **An applied step never changes.** Deploy skips a step the ledger holds with the same name and
  checksum, and refuses a step whose number the ledger holds under another name or checksum.
- **Numbers only go up and are never reused.** Deploy refuses a step that is not applied but is
  numbered at or below the highest applied number.
- Steps applied everywhere are pruned from the tree; `bin/dh releases` lists the ledger.
- **Hooks change no stored rows.** No `on-run-start` or `on-run-end`; a model's `pre_hook` or
  `post_hook` may only `set` or `analyze` (ducklint `H1-hook`).

## Consequences

Every release is a deploy on top of production. Rehearse it on a copy of production's warehouse
(docs/runbooks/releases.md): the ledger and the runs (`bin/dh status`, `bin/dh runs`) say what
production has done.
