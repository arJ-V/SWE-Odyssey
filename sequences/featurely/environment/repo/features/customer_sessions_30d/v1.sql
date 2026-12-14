-- customer_sessions_30d v1: app sessions started in [$as_of - 30 days, $as_of).
SELECT customer_id AS entity_id,
       count(*) AS value
FROM known_sessions
WHERE event_time >= $as_of - INTERVAL 30 DAY
  AND event_time < $as_of
GROUP BY customer_id
