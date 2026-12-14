Checkout is launching scheduled delivery and loyalty next week, and they will start producing the
new order fields as soon as our contract has them. Please evolve the `orders.v2` contract:

- `delivery_speed` gains `SCHEDULED`;
- a new optional `promised_window` with `start` and `end` (both timestamps), and a new optional
  `loyalty_id` (string);
- `promotions`, a list of `{code, amount_minor}`, replaces `coupon_code`. Keep `coupon_code`
  readable for old orders (`GET /v1/orders/{id}` still returns an old order's `coupon_code`, as it
  does today) and mark it deprecated, but stop using it in our own code: an old order's coupon
  becomes a one-element promotions list in our tables, with `amount_minor` 0 (old orders don't say
  what the coupon took off).

Orders written before and after the change must both land exactly. They land in new columns
`orders.promised_start`, `orders.promised_end` and `orders.loyalty_id`, and in a new table
`order_promotions (order_id, code, amount_minor)`. `GET /v1/orders/{id}` returns `promised_start`,
`promised_end`, `loyalty_id` and `promotions` (a list of `{code, amount_minor}`). In finance's
export, the coupon column becomes `promotions_minor`: the total of the order's promotions.

Our documented rules still hold. `streamctl verify` must pass, and the change ships with
`streamctl deploy`.
