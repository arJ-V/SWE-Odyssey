-- Finance: invoiced revenue per calendar month and currency. Void invoices are not revenue.
-- 2023 and earlier come only from the legacy import (docs/warehouse/catalog.yaml, raw.invoices).
CREATE OR REPLACE VIEW marts.revenue_by_month AS
SELECT date_trunc('month', issued_at)::DATE AS month,
       currency,
       count(*) AS invoices,
       sum(total_amount) AS revenue,
       sum(tax_amount) AS tax
FROM raw.invoices
WHERE status <> 'void'
GROUP BY 1, 2;
