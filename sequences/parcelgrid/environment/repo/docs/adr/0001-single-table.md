# ADR 0001: One table, written only through entity classes

Status: accepted

## Context

A parcel's history, its state and everything derived from them are read together and grow
together. We keep them in one DynamoDB table, `parcelgrid`, with composite keys. A single table
only stays understandable if every item type has a known key grammar, and it only stays correct
if nobody writes an item "by hand" with a key or attribute that is slightly off.

## Decision

- Every item type is an **entity class** in `model/entities.py`. The class states its key
  templates and its kind (source, derived or record) and owns every write to that item type.
- `model/table.py` is the only module that calls DynamoDB's write operations. Functions, tools,
  projections and deploy code call entity classes; they never call `put_item`, `update_item`
  or the other write operations themselves, and they do not reach around the entity classes into
  `model/table.py` to write.
- Every entity's key grammar is documented in `docs/keys.md`.

`gridctl verify` enforces both halves (rules `H1-entity-writes` and `H1-key-grammar`).

## Consequences

- A new item type, or a new attribute that an index or another component depends on, starts in
  `model/entities.py` and `docs/keys.md`.
- Reads may go through `model/table.py` directly (queries, scans); writes may not.
- Conditions on writes (for example "only if this is newer than what is stored") belong to the
  entity class, where every writer gets them.
