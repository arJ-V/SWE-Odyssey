-- Finance: cash in and out per day and currency, the treasury sheet's daily lines.
--
-- Money in is a payment's amount on the day it settled: the processor pays out on settlement, so
-- a capture is not cash yet (the capture side is daily_captures, reconciled against the
-- processor's file). Money out is a completed refund on the day it was created. Payments and
-- refunds carry no currency of their own; it is their invoice's. A payment or refund whose
-- invoice the warehouse lacks (dq payments_reference_invoices) keeps a NULL currency rather than
-- dropping out of the totals.
--
-- Reads raw, so every figure is the row's current state: a payment settled and later refunded
-- counts once on each side, on its own day. Days with neither movement are absent; the running
-- balance per currency (cumulative_net) carries over them.
CREATE OR REPLACE VIEW marts.cash_flow_daily AS
WITH money_in AS (
    SELECT CAST(p.settled_at AS DATE) AS day,
           i.currency,
           count(*) AS settlements,
           sum(p.amount) AS amount_in
    FROM raw.payments p
    LEFT JOIN raw.invoices i ON i.id = p.invoice_id
    WHERE p.status = 'settled' AND p.settled_at IS NOT NULL
    GROUP BY 1, 2
),
money_out AS (
    SELECT CAST(r.created_at AS DATE) AS day,
           i.currency,
           count(*) AS refunds,
           sum(r.amount) AS amount_out
    FROM raw.refunds r
    LEFT JOIN raw.payments p ON p.id = r.payment_id
    LEFT JOIN raw.invoices i ON i.id = p.invoice_id
    WHERE r.status = 'completed' AND r.created_at IS NOT NULL
    GROUP BY 1, 2
),
days AS (
    SELECT coalesce(a.day, b.day) AS day,
           coalesce(a.currency, b.currency) AS currency,
           coalesce(a.settlements, 0) AS settlements,
           coalesce(a.amount_in, 0) AS amount_in,
           coalesce(b.refunds, 0) AS refunds,
           coalesce(b.amount_out, 0) AS amount_out
    FROM money_in a
    FULL OUTER JOIN money_out b ON a.day = b.day AND a.currency IS NOT DISTINCT FROM b.currency
)
SELECT day,
       currency,
       settlements,
       amount_in,
       refunds,
       amount_out,
       amount_in - amount_out AS net,
       sum(amount_in - amount_out) OVER (PARTITION BY currency ORDER BY day
                                         ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) AS cumulative_net
FROM days;
