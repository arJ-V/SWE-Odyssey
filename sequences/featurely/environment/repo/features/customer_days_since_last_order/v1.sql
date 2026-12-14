-- customer_days_since_last_order v1 (deprecated): calendar days between the date of the customer's
-- last order event and the cutoff's date.
SELECT customer_id AS entity_id,
       date_diff('day', CAST(max(event_time) AS DATE), CAST($as_of AS DATE)) AS value
FROM known_orders
WHERE event_time < $as_of
GROUP BY customer_id
