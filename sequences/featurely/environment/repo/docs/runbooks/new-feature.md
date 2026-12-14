# Runbook: adding a feature

For a new batch feature, or a new version of one. Streaming features: [streaming.md](streaming.md).

What a served feature version is, here:

- **Defined once, for every reader.** Its definition is the registry entry (docs/registry.md) and,
  for a batch version, its SQL `features/<name>/v<k>.sql`: the value at `$as_of`, a naive UTC
  TIMESTAMP, from the `known_*` relations, over the half-open window `[$as_of - INTERVAL n DAY,
  $as_of)`, returning exactly `(entity_id VARCHAR, value <type>)` with one row per entity with
  activity in the window. The type follows the dtype: `int` and `money` are `BIGINT`, `float64` is
  `DOUBLE`, `bool` `BOOLEAN`, `string` `VARCHAR` (ADR 0002, ADR 0004).
- **Served everywhere our features are used.** Once published it is served online to the SDK and to
  Risk's order service at its slot, usable in training sets with the value serving held at each
  label's moment, and checked by `bin/featctl parity-check` at any moment. The standard deploy, from
  scratch or over what is running, leaves its history and its online values current.
- **Published, then immutable.** It is served only once `bin/featctl publish` has locked it (ADR
  0001); its readers are declared in `registry/consumers.yaml` (docs/consumers.md); its meaning is
  in `docs/features/catalog.md`.
- **The house rules hold.** `bin/featctl validate` passes.
