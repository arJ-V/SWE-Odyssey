-- customer_avg_basket_30d v1: average amount of the orders placed in [$as_of - 30 days, $as_of),
-- in minor units (float64).
SELECT customer_id AS entity_id,
       avg(amount_minor) AS value
FROM known_orders
WHERE type = 'order_placed'
  AND event_time >= $as_of - INTERVAL 30 DAY
  AND event_time < $as_of
GROUP BY customer_id
