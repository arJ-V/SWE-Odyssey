-- Finance: failed card payments per authorization day and method, and how many were recovered.
--
-- A payment is authorized when the order is invoiced and captured by the processor's nightly run;
-- a capture the processor declines leaves the payment 'failed'. The day here is the
-- authorization's, so a day's attempts are fixed once its capture run is over and the rate does
-- not move with the capture schedule. A failed payment is recovered when the same invoice later
-- has a captured or settled payment (the customer paid again, by card or otherwise); credit
-- control chases the rest.
--
-- Reads raw only. Payments still waiting for their capture run count as attempts that have not
-- failed, so the latest day's rate is provisional until its run has happened.
CREATE OR REPLACE VIEW marts.payment_failures AS
WITH attempts AS (
    SELECT id, invoice_id, method, amount, status, authorized_at, CAST(authorized_at AS DATE) AS authorized_on
    FROM raw.payments
    WHERE authorized_at IS NOT NULL
),
recovered AS (
    SELECT DISTINCT f.id
    FROM attempts f
    JOIN raw.payments r
      ON r.invoice_id = f.invoice_id
     AND r.id <> f.id
     AND r.status IN ('captured', 'settled')
     AND r.authorized_at >= f.authorized_at
    WHERE f.status = 'failed'
)
SELECT a.authorized_on,
       a.method,
       count(*) AS attempts,
       count(*) FILTER (WHERE a.status = 'failed') AS failed,
       coalesce(sum(a.amount) FILTER (WHERE a.status = 'failed'), 0) AS failed_amount,
       round(count(*) FILTER (WHERE a.status = 'failed') / count(*), 4) AS failure_rate,
       count(r.id) AS recovered,
       count(*) FILTER (WHERE a.status = 'failed') - count(r.id) AS unrecovered
FROM attempts a
LEFT JOIN recovered r ON r.id = a.id
GROUP BY 1, 2;
