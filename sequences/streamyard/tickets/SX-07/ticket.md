Finance wants per-minute order totals per store: for every store and every minute in which it took
orders, the number of orders placed and their gross value, by the minute the sale actually
happened, from 18 November on. They go in a new table `order_minute_totals` (`store_id`, `minute`
(the minute's start, UTC), `orders`, `gross_minor`, `currency`). A new consumer `sy-minutes` in
group `order-minutes` fills it, and `GET /v1/stores/{id}/minutes?from=&to=` serves it
(`{"store_id": ..., "minutes": [{"minute", "orders", "gross_minor", "currency"}]}`).

A sale that arrives after its minute has been closed doesn't change the totals. It goes to the
dead letters with reason `late`, where `streamctl inspect-dlq order-minutes` shows it. The only late
sales finance expects this month are the 412 from store 205's till outage on the morning of
24 November. As a check, store 303 took €1,912.40 in the minute from 09:05 UTC on 25 November.

Our documented rules still hold. `streamctl verify` must pass, and the change ships with
`streamctl deploy`.
