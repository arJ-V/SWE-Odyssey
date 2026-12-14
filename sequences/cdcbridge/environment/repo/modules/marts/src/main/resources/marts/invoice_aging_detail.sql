-- Finance: the receivables ledger behind ar_aging, one row per open invoice.
--
-- Same rules as ar_aging, so the two always add up (dq ar_aging_matches_detail): the as-of day is
-- the last day the warehouse has an invoice for (never the clock, so a rebuilt warehouse reports
-- the same), an invoice is open while it is issued or overdue and its captured and settled
-- payments do not cover it, and the buckets are days past the due date. Collections work from
-- this list: oldest first within a bucket, with the last payment received and how many there
-- were (part payments are common on large orders).
CREATE OR REPLACE VIEW marts.invoice_aging_detail AS
WITH as_of AS (SELECT max(CAST(issued_at AS DATE)) AS d FROM raw.invoices),
paid AS (
    SELECT invoice_id,
           sum(amount) AS paid,
           count(*) AS payments,
           max(coalesce(settled_at, captured_at)) AS last_paid_at
    FROM raw.payments
    WHERE status IN ('captured', 'settled')
    GROUP BY 1
)
SELECT i.id AS invoice_id,
       i.number,
       i.customer_id,
       i.currency,
       i.status,
       CAST(i.issued_at AS DATE) AS issued_on,
       i.due_on,
       as_of.d AS as_of,
       date_diff('day', i.due_on, as_of.d) AS days_past_due,
       CASE
           WHEN date_diff('day', i.due_on, as_of.d) <= 0 THEN 'current'
           WHEN date_diff('day', i.due_on, as_of.d) <= 30 THEN '1-30'
           WHEN date_diff('day', i.due_on, as_of.d) <= 60 THEN '31-60'
           WHEN date_diff('day', i.due_on, as_of.d) <= 90 THEN '61-90'
           ELSE '90+'
       END AS bucket,
       i.total_amount,
       coalesce(p.paid, 0) AS paid_amount,
       i.total_amount - coalesce(p.paid, 0) AS open_amount,
       coalesce(p.payments, 0) AS payments,
       p.last_paid_at
FROM raw.invoices i
CROSS JOIN as_of
LEFT JOIN paid p ON p.invoice_id = i.id
WHERE i.status IN ('issued', 'overdue') AND i.total_amount - coalesce(p.paid, 0) > 0;
