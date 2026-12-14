-- The revenue part of each invoice: its revenue lines (int_revenue__lines: tax left out, USD at the rate of
-- the month the invoice was issued). Receivables read invoice lines only from here, so the lines have one
-- definition (ADR 0011). What is owed is the invoice's amount due, tax included; this is the part of it
-- that is revenue, which the bad-debt allowance reserves.
with lines as (

    select invoice_id, amount_usd from {{ ref('int_revenue__lines') }}

)

select
    invoice_id,
    cast(count(*) as bigint) as revenue_lines,
    cast(sum(amount_usd) as decimal(18, 2)) as revenue_usd
from lines
group by invoice_id
