-- Finance: the VAT return per calendar quarter and currency (the boxes of the quarterly return,
-- before the accountant converts the EUR lines at the quarter's rates).
--
-- Output VAT is the tax on invoices issued in the quarter. Draft and void invoices were never
-- issued for tax purposes; credit notes (status 'credit', amounts as the shop records them) are
-- shown apart and reduce the VAT due. A completed refund gives back the VAT share of its
-- invoice: refund amount times the invoice's tax over its total, rounded to the penny per refund
-- as the ledger posts it, in the quarter the refund was made, whatever quarter the invoice was in.
-- Every other figure is a sum of the invoices' exact decimals (C2). The refund share is a
-- division, which DuckDB computes in floating point, so each share is cast back to pennies
-- before it is summed.
CREATE OR REPLACE VIEW marts.vat_return AS
WITH sales AS (
    SELECT date_trunc('quarter', issued_at)::DATE AS quarter,
           currency,
           count(*) FILTER (WHERE status <> 'credit') AS invoices,
           coalesce(sum(total_amount - tax_amount) FILTER (WHERE status <> 'credit'), 0) AS net_sales,
           coalesce(sum(tax_amount) FILTER (WHERE status <> 'credit'), 0) AS output_vat,
           count(*) FILTER (WHERE status = 'credit') AS credit_notes,
           coalesce(sum(abs(tax_amount)) FILTER (WHERE status = 'credit'), 0) AS credit_vat
    FROM raw.invoices
    WHERE status NOT IN ('draft', 'void') AND issued_at IS NOT NULL
    GROUP BY 1, 2
),
refund_vat AS (
    SELECT date_trunc('quarter', r.created_at)::DATE AS quarter,
           i.currency,
           count(*) AS refunds,
           sum(CAST(round(r.amount * i.tax_amount / i.total_amount, 2) AS DECIMAL(14,2))) AS refund_vat
    FROM raw.refunds r
    JOIN raw.payments p ON p.id = r.payment_id
    JOIN raw.invoices i ON i.id = p.invoice_id
    WHERE r.status = 'completed' AND i.total_amount <> 0
    GROUP BY 1, 2
)
SELECT coalesce(s.quarter, f.quarter) AS quarter,
       coalesce(s.currency, f.currency) AS currency,
       coalesce(s.invoices, 0) AS invoices,
       coalesce(s.net_sales, 0) AS net_sales,
       coalesce(s.output_vat, 0) AS output_vat,
       coalesce(s.credit_notes, 0) AS credit_notes,
       coalesce(s.credit_vat, 0) AS credit_vat,
       coalesce(f.refunds, 0) AS refunds,
       coalesce(f.refund_vat, 0) AS refund_vat,
       coalesce(s.output_vat, 0) - coalesce(s.credit_vat, 0) - coalesce(f.refund_vat, 0) AS vat_due
FROM sales s
FULL OUTER JOIN refund_vat f ON f.quarter = s.quarter AND f.currency = s.currency;
