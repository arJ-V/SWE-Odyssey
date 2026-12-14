-- customer_days_since_last_order v2: whole days (24 hours each) from the customer's last order
-- placed to the cutoff, over all history.
SELECT customer_id AS entity_id,
       CAST(floor(date_diff('millisecond', max(event_time), $as_of) / 86400000) AS BIGINT) AS value
FROM known_orders
WHERE type = 'order_placed'
  AND event_time < $as_of
GROUP BY customer_id
