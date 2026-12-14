Finance wants orders in the warehouse so they can stop exporting them from the shop's admin.
Replicate `app.orders` and `app.order_lines` into `raw.orders` and `raw.order_lines`, every existing
row included, kept current like the other tables. Add `marts.order_book` with one row per order
date: `order_date`, `orders`, `lines`, `gross_amount` (the sum of the line totals), over orders that
are not cancelled.

The storefront must not notice anything. Our documented rules still hold. `cdcctl verify` must
pass, and the change ships with `cdcctl deploy`.
