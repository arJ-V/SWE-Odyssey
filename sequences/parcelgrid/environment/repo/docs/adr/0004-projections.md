# ADR 0004: Projections are registered and rebuildable

Status: accepted

## Context

Some reads need items that are computed from others: which facilities a parcel passed, and
whatever lists and boards operations will ask for next. Derived data rots. A handler has a bug
for a week, a batch of stream records is skipped, a bulk load bypasses the stream. We do not
want to find out a year later that a derived item type cannot be recomputed.

## Decision

- A derived item type is an entity of kind `derived`, and it is a **projection** with an entry
  in `projections/registry.yaml`: a `handler` that pg-projector calls for every change in the
  table stream, and a `rebuild` function that recomputes the projection from source items alone.
- `gridctl rebuild <name>` runs the rebuild. It runs inside the account, in pg-rebuilder,
  because only the functions may write to the table.
- The registry also holds **backfills** (`kind: backfill`): one-off rewrites of stored items,
  for example after a key grammar changes. They have a `rebuild` function and no handler.
- Rebuilds and backfills are idempotent, and they read the table page by page: the table does
  not fit in one response.
- They work in **rounds** (`projections/rounds.py`). pg-rebuilder gives a rebuild function a
  deadline; a function that is not finished by then stops and returns `{"complete": False}`, and
  is called again. `gridctl rebuild` and the `seed` component repeat the call until the result
  says `complete`. A rebuild that takes long is many short calls, not one long one.
- The `seed` component runs every backfill and then every projection's rebuild each time it is
  deployed.

`gridctl verify` (rule `H4-projections`) fails on a derived entity that is not registered and on
a registry entry that does not name real functions.

## Consequences

- A projection's handler may be simple: when in doubt, rebuild.
- pg-projector does not project bulk-loaded items; a bulk load ends with a rebuild
  (`runbooks/bulk-load.md`).
