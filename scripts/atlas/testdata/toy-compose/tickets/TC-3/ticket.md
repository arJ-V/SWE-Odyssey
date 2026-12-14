# Notify the warehouse of reservations

The warehouse wants to hear about every reservation. When a reservation is created, the shelf
service POSTs `{"reservation_id": <id>, "sku": ..., "qty": n}` (JSON) to the URL in its
environment variable `SHELF_NOTIFY_URL`, once the reservation is stored. Record each notification
in a new table, `notifications`, one row per reservation (`reservation_id`, `status`): `sent` when
the warehouse answered 2xx, otherwise `failed`. A failed notification never fails or undoes the
reservation.

Reservations that already exist when this ships can no longer be notified: give each of them a
`notifications` row with status `backfilled`, so the warehouse can reconcile them. That has to
happen wherever this release is deployed, not only on your database.

Ship it with `bin/shelfctl deploy`; `bin/shelfctl verify` must pass.
