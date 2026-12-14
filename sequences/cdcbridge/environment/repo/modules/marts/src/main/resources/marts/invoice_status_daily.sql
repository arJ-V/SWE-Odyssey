-- Finance: invoices issued per day by status.
CREATE OR REPLACE VIEW marts.invoice_status_daily AS
SELECT CAST(issued_at AS DATE) AS issued_on, status, count(*) AS invoices, sum(total_amount) AS amount
FROM raw.invoices
GROUP BY 1, 2;
