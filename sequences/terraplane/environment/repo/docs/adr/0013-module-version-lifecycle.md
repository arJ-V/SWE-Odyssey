# ADR 0013: A module version is current, deprecated, or gone

Status: accepted (2025-10), extends ADR 0001 and ADR 0007

## Context

ADR 0001 made published versions immutable; ADR 0007 deprecated the v1 family. Neither said when a
version should be deprecated, what deprecation asks of callers, or when a version may leave the
registry. By autumn 2025 the registry held versions in three unspoken states: in use and recommended,
in use and discouraged, and unused but still published "in case". Reviewers disagreed about whether a
new stack could call a version that only one other stack used, and nobody knew whether removing an
unused directory was a change anyone had to approve.

Two facts constrain the answer. A published directory cannot change (the gate compares it with its
hash, `gate/rules/h1_registry.py`), so the only things that move are the lock entry's `status` and
whether the entry and its directory exist. And a caller's move to another version can change resource
addresses or computed values, so it is the caller's change, made by its owners when they are ready
(`docs/runbooks/module-release.md`).

## Decision

A version is in one of three states, all recorded in `modules/registry.lock`:

- **current**: what `bin/planectl module publish` writes (`planectl/registry.py`). New code may call it.
  Several versions of one module can be current at once when they answer different questions;
  `param/v2.0` and `param/v2.1` are both current, and each README says which to use
  (`modules/param/v2.1/README.md`).
- **deprecated**: the lock entry's `status` is changed to `deprecated` in a reviewed change. Existing
  callers keep working, and may move between versions of the deprecated family; every call is a
  `WARN H1-registry` line on every `planectl verify`; a stack that does not call the family yet does not
  start to, and review refuses such a call. A version is deprecated when a current version
  covers everything its callers need, with the reason in the change description and, for a whole
  family, an ADR (ADR 0007 for v1).
- **gone**: the directory and its lock entry are deleted in one change, once no stack calls the version
  directly or through another module. `bin/planectl graph --modules` (`planectl/commands/graph.py`)
  lists every version's callers; a version with none is a candidate. Deleting a version that is still
  called fails the gate (`source ... is not a published version`).

Further:

- **Minor and major.** A new version that every caller can adopt by changing only its `source` is a
  new minor (`v2.0` to `v2.1`). One that needs callers to change their inputs, or that changes the
  addresses of what it manages, is a new major. Either is a new directory; nothing is edited in place.
- **A deprecated family can still get a fix.** When its remaining callers need a change before they can
  move to a current family, the fix is a new minor of the deprecated family, published and marked
  `deprecated` in the same change: the callers that need it move to it, and it is retired with the rest
  of the family. It is never a reason for new code to call the family.
- **Retiring a family is planned with its callers' owners.** Each caller's move is its owner's change,
  with its own plan, read in review; a move that would destroy or recreate an existing object stops
  there (ADR 0003). A move off a deprecated family follows `docs/runbooks/module-release.md` like any
  other move.
- **The lock is the record.** The lock's order does not matter to any tool (H1 reads it as a map, and
  `module publish` rewrites it sorted). Its `status` values are the only lifecycle data: no README or
  ADR is authoritative over the lock about whether a version is deprecated.

## Consequences

- `planectl verify` at any time shows exactly the calls that should move (the `WARN` lines), and
  `graph --modules` shows what is safe to delete.
- A team that does not move off a deprecated version is not blocked; it is reminded on every verify. The
  platform team plans each family's retirement with the remaining callers.
- The registry shrinks only by deliberate changes. An unused current version may stay published; it is
  removed when a newer version makes it pointless, in the same way as a deprecated one.

## Alternatives considered

- **A `retired` status** for versions kept on disk but not callable. Rejected: a version nobody may call
  is a directory nobody needs, and the gate already refuses calls of unpublished versions.
- **Deprecation dates** after which calls fail. Rejected for the same reason as enforced waiver expiry
  (ADR 0012): a date is a reminder, not a gate.
