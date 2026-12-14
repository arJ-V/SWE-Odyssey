-- customer_refunds_90d v1: refunds issued in [$as_of - 90 days, $as_of), partial or full.
SELECT customer_id AS entity_id,
       count(*) AS value
FROM known_refunds
WHERE event_time >= $as_of - INTERVAL 90 DAY
  AND event_time < $as_of
GROUP BY customer_id
