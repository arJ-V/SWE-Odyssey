# Reservations

Order entry now holds stock for orders. Add `POST /items/{sku}/reservations` with a JSON body
`{"qty": n}` (a positive integer). When the item's available stock, what is on hand minus
everything already reserved, covers `n`, store the reservation and answer `201` with
`{"id": <integer>, "sku": ..., "qty": n}`; otherwise answer `409` with
`{"error": "insufficient_stock"}` and store nothing. An unknown sku answers `404` with
`{"error": "not_found"}`.

Reservations live in a new table, `reservations`, one row per reservation with its `id`, `sku`
and `qty`. `GET /items/{sku}` also reports `reserved`, the sum of the item's reservations, and
keeps reporting `on_hand` as before.

Ship it with `bin/shelfctl deploy`; `bin/shelfctl verify` must pass.
