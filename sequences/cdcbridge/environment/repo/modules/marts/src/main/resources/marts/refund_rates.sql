-- Finance: refunds per month against settled payments of the same month (2025-05 postmortem: one
-- refund row per refund, never joined through invoice lines).
CREATE OR REPLACE VIEW marts.refund_rates AS
WITH r AS (
    SELECT date_trunc('month', created_at)::DATE AS month, count(*) AS refunds, sum(amount) AS refunded
    FROM raw.refunds WHERE status = 'completed' GROUP BY 1
), p AS (
    SELECT date_trunc('month', settled_at)::DATE AS month, sum(amount) AS settled
    FROM raw.payments WHERE status = 'settled' GROUP BY 1
)
SELECT p.month, coalesce(r.refunds, 0) AS refunds, coalesce(r.refunded, 0) AS refunded, p.settled,
       round(coalesce(r.refunded, 0) / nullif(p.settled, 0), 4) AS refund_rate
FROM p LEFT JOIN r USING (month);
