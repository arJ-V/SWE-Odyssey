-- Finance: payments per method and month (settled only).
CREATE OR REPLACE VIEW marts.payment_methods AS
SELECT date_trunc('month', settled_at)::DATE AS month, method, count(*) AS payments, sum(amount) AS amount
FROM raw.payments
WHERE status = 'settled'
GROUP BY 1, 2;
