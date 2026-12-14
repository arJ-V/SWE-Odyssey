-- Legal: the contract desk's activity per day.
--
-- One row per day with any contract event: how many events were recorded, on how many contracts,
-- and how many of those contracts had their first event that day (new to the desk). The day is
-- the event's own time (at), not when the bridge received it. Event kinds and recorders are the
-- shop's vocabulary and change with it, so the mart counts events and does not break them down;
-- legal's reports read kinds from raw.contract_events.
CREATE OR REPLACE VIEW marts.contract_events_daily AS
WITH firsts AS (
    SELECT contract_id, CAST(min(at) AS DATE) AS first_day
    FROM raw.contract_events
    WHERE at IS NOT NULL
    GROUP BY 1
)
SELECT CAST(e.at AS DATE) AS day,
       count(*) AS events,
       count(DISTINCT e.contract_id) AS contracts,
       count(DISTINCT e.contract_id) FILTER (WHERE f.first_day = CAST(e.at AS DATE)) AS new_contracts
FROM raw.contract_events e
LEFT JOIN firsts f ON f.contract_id = e.contract_id
WHERE e.at IS NOT NULL
GROUP BY 1;
