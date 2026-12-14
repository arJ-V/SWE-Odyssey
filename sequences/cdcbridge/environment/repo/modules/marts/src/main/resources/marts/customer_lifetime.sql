-- Finance: what each customer has bought and paid over their whole time with us, per currency.
--
-- The customer is the invoice's customer id (the shop's), so the mart needs no customer table and
-- covers the legacy-imported years as well. An invoice counts once it is issued (not draft, not
-- void; credit notes are netted into the invoiced amount as the shop records them). Paid is
-- captured and settled payments against those invoices; refunded is completed refunds of those
-- payments. active_months counts the calendar months with at least one invoice, so a customer
-- who orders every month of a year has 12 whatever their volume.
CREATE OR REPLACE VIEW marts.customer_lifetime AS
WITH inv AS (
    SELECT id, customer_id, currency, total_amount, issued_at
    FROM raw.invoices
    WHERE status NOT IN ('draft', 'void') AND customer_id IS NOT NULL
),
pay AS (
    SELECT p.invoice_id, sum(p.amount) AS paid
    FROM raw.payments p
    WHERE p.status IN ('captured', 'settled')
    GROUP BY 1
),
ref AS (
    SELECT p.invoice_id, sum(r.amount) AS refunded
    FROM raw.refunds r
    JOIN raw.payments p ON p.id = r.payment_id
    WHERE r.status = 'completed'
    GROUP BY 1
)
SELECT inv.customer_id,
       inv.currency,
       CAST(min(inv.issued_at) AS DATE) AS first_invoice_on,
       CAST(max(inv.issued_at) AS DATE) AS last_invoice_on,
       count(*) AS invoices,
       count(DISTINCT date_trunc('month', inv.issued_at)) AS active_months,
       sum(inv.total_amount) AS invoiced_amount,
       coalesce(sum(pay.paid), 0) AS paid_amount,
       coalesce(sum(ref.refunded), 0) AS refunded_amount,
       sum(inv.total_amount) - coalesce(sum(pay.paid), 0) AS unpaid_amount,
       round(sum(inv.total_amount) / count(*), 2) AS average_invoice
FROM inv
LEFT JOIN pay ON pay.invoice_id = inv.id
LEFT JOIN ref ON ref.invoice_id = inv.id
GROUP BY 1, 2;
