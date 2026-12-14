# Item detail with stock on hand

Order entry needs to look up one item and see how many we have. Add `GET /items/{sku}` to the
shelf service. It answers `200` with `{"sku": ..., "name": ..., "on_hand": ...}`, where
`on_hand` is the item's stock according to the warehouse feed: every movement the warehouse has
recorded for that sku, added up (an item without movements has 0). An unknown sku answers `404`
with `{"error": "not_found"}`.

Ship it with `bin/shelfctl deploy`. `bin/shelfctl verify` must pass, and `GET /items` keeps
working as it does.
