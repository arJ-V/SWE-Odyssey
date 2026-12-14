Customers want to leave delivery notes on an order ("leave at the back door", "call on arrival").

Add `notes` to orders: optional free text, at most 2,000 characters, set with
`PATCH /api/v1/orders/:id` (`null` clears it), returned with the order wherever we return orders
(partners' order events included), and printed on the warehouse's picking list. Notes sit behind a
new flag, `order_notes`, off by default and turned on per customer: for a customer without it, `notes`
is not in their responses, and a request that sets notes gets 422 with error code `feature_disabled`.

The warehouse also needs `GET /api/v1/orders?has_notes=true`: orders with notes, newest `placed_at`
first, backed by an index `index_orders_on_placed_at_with_notes` on `orders (placed_at)` where
`notes IS NOT NULL`.

Notes often hold phone numbers, so their text must never reach the audit trail.

`shiftctl verify` must pass.
