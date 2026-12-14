# What a teammate would tell you first

- **Key grammar.** Every item type and every use of the index is an entity class in
  `model/entities.py` with its key templates, and `docs/keys.md` documents the same grammar;
  `gridctl verify` compares them and rejects table writes outside `model/`. An entity that uses
  the index declares `GSI1PK` / `GSI1SK` templates and gets a row in a table with those columns.
- **The index is sparse.** An item is in `GSI1` only while it carries both key attributes, so
  "on the board" is "has the attributes" and taking a parcel off the board is removing them.
- **Projections.** Derived data is an entity of kind `derived` with an entry in
  `projections/registry.yaml`: a `handler` that pg-projector calls for every change in the
  table stream and a `rebuild` function for `gridctl rebuild <name>` (run inside pg-rebuilder).
  An unregistered derived entity fails verify. The projector ignores bulk-loaded items, which is
  why a bulk load ends with a rebuild; the `seed` component rebuilds every projection.
- A projection that writes to the state item creates another stream record for that item. Only
  act when the event behind the state changed, or the handler feeds itself.
- **Reads.** A query or scan returns at most 1 MB per request and applies `Limit` before a filter
  expression, so "filter, limit 25" does not give 25 results; page with the last evaluated key.
- **API releases.** A new route is not live on the `prod` stage until the `API_RELEASE` marker in
  the tracking component changes and the component is deployed.
- `model/` and `projections/` are packaged into every function: deploy every component.
