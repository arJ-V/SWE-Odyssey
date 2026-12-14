-- Legal: contracts that have not reached their end date, with what legal needs to prepare each
-- renewal.
--
-- The as-of day is the last day the warehouse has a contract change for (never the clock). A
-- contract is listed while its end date is on or after that day, whatever its status, and
-- renewal_window buckets the days left. term_days is the contract's length from start to end, as
-- the renewal offer repeats it. The renewal letter quotes the contract's clauses, so the mart
-- says whether the terms are on file (present and not empty) and how long they are; a renewal
-- without terms on file goes to legal's archive request queue (export renewals-due).
-- last_event_at is the contract's latest event.
CREATE OR REPLACE VIEW marts.contract_renewals AS
WITH as_of AS (SELECT max(CAST(updated_at AS DATE)) AS d FROM raw.contracts),
events AS (
    SELECT contract_id, count(*) AS events, max(at) AS last_event_at
    FROM raw.contract_events
    GROUP BY 1
)
SELECT c.id AS contract_id,
       c.customer_id,
       c.title,
       c.status,
       c.value,
       c.starts_on,
       c.ends_on,
       date_diff('day', c.starts_on, c.ends_on) AS term_days,
       as_of.d AS as_of,
       date_diff('day', as_of.d, c.ends_on) AS days_to_end,
       CASE
           WHEN date_diff('day', as_of.d, c.ends_on) <= 30 THEN '0-30'
           WHEN date_diff('day', as_of.d, c.ends_on) <= 90 THEN '31-90'
           WHEN date_diff('day', as_of.d, c.ends_on) <= 180 THEN '91-180'
           ELSE '180+'
       END AS renewal_window,
       coalesce(length(c.terms), 0) > 0 AS terms_on_file,
       length(c.terms) AS terms_length,
       coalesce(e.events, 0) AS events,
       e.last_event_at
FROM raw.contracts c
CROSS JOIN as_of
LEFT JOIN events e ON e.contract_id = c.id
WHERE c.ends_on >= as_of.d;
