-- Finance: open receivables by age bucket, as of the last day the warehouse has invoices for.
CREATE OR REPLACE VIEW marts.ar_aging AS
WITH as_of AS (SELECT max(CAST(issued_at AS DATE)) AS d FROM raw.invoices),
paid AS (
    SELECT invoice_id, sum(amount) AS paid FROM raw.payments WHERE status IN ('captured', 'settled') GROUP BY 1
)
SELECT CASE
           WHEN date_diff('day', i.due_on, as_of.d) <= 0 THEN 'current'
           WHEN date_diff('day', i.due_on, as_of.d) <= 30 THEN '1-30'
           WHEN date_diff('day', i.due_on, as_of.d) <= 60 THEN '31-60'
           WHEN date_diff('day', i.due_on, as_of.d) <= 90 THEN '61-90'
           ELSE '90+'
       END AS bucket,
       i.currency,
       count(*) AS invoices,
       sum(i.total_amount - coalesce(p.paid, 0)) AS open_amount
FROM raw.invoices i CROSS JOIN as_of LEFT JOIN paid p ON p.invoice_id = i.id
WHERE i.status IN ('issued', 'overdue') AND i.total_amount - coalesce(p.paid, 0) > 0
GROUP BY 1, 2;
