-- customer_support_tickets_90d v1: support tickets opened in [$as_of - 90 days, $as_of).
SELECT customer_id AS entity_id,
       count(*) AS value
FROM known_support
WHERE event_time >= $as_of - INTERVAL 90 DAY
  AND event_time < $as_of
GROUP BY customer_id
